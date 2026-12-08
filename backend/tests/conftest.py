"""Shared pytest fixtures.

`client` (Stage 1) is unchanged.

Database-backed API tests (Module 2B-2 onwards) use:

* rollback_session     one connection + outer transaction; the Session joins it with
                       SAVEPOINTs, so the service's commit() only releases a savepoint
                       and EVERYTHING is rolled back after each test. Your dev data is
                       never touched. SKIPPED if PostgreSQL is unreachable.
* auth_settings        a Settings object that ignores your real .env file
* auth_client_factory  builds a TestClient wired to rollback_session and auth_settings
* auth_client          the default client (sends a trusted Origin header)
* make_user            inserts a user directly (committed inside the test transaction)
* make_session         inserts a login session directly and returns its raw token
"""

import uuid
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.security import generate_session_token, hash_password, hash_token
from app.db.session import get_db, get_engine
from app.main import create_app
from app.models import AuthSession, User

TEST_ORIGIN = "http://localhost:5173"
TEST_SECRET_KEY = "test-only-secret-key-0123456789-abcdefghijklmnop"
TEST_PASSWORD = "Tr0ub4dor&3-horse"


@pytest.fixture
def client() -> Iterator[TestClient]:
    """A test client with a fresh app; dependency overrides are cleared afterwards."""
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


# ------------------------------------------------------------------ database-backed fixtures


@pytest.fixture
def rollback_session() -> Iterator[Session]:
    try:
        connection = get_engine().connect()
    except (DBAPIError, OSError):
        pytest.skip("PostgreSQL not reachable. Run: docker compose up -d postgres")
    outer = connection.begin()
    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
        autoflush=False,
        expire_on_commit=False,
    )
    try:
        yield session
    finally:
        session.close()
        outer.rollback()  # discards everything the test (and the app code) wrote
        connection.close()


@pytest.fixture
def auth_settings() -> Settings:
    # _env_file=None so a developer's real .env cannot influence the tests.
    return Settings(_env_file=None, cors_origins=TEST_ORIGIN, secret_key=TEST_SECRET_KEY)


@pytest.fixture
def auth_client_factory(
    rollback_session: Session, auth_settings: Settings
) -> Iterator[Callable[..., TestClient]]:
    """Return build(settings=None, send_origin=True) -> TestClient.

    The app runs WITHOUT its lifespan, so the shared engine is never disposed in the
    middle of a test. Unexpected server errors become 500 responses, not test crashes.
    """
    created: list[tuple] = []

    def build(settings: Settings | None = None, *, send_origin: bool = True) -> TestClient:
        active = settings or auth_settings
        app = create_app()
        app.dependency_overrides[get_db] = lambda: rollback_session
        app.dependency_overrides[get_settings] = lambda: active
        headers = {"Origin": TEST_ORIGIN} if send_origin else {}
        test_client = TestClient(app, raise_server_exceptions=False, headers=headers)
        created.append((app, test_client))
        return test_client

    yield build
    for app, test_client in created:
        test_client.close()
        app.dependency_overrides.clear()


@pytest.fixture
def auth_client(auth_client_factory: Callable[..., TestClient]) -> TestClient:
    return auth_client_factory()


@lru_cache(maxsize=None)
def _hash_for(password: str) -> str:
    return hash_password(password)  # Argon2 is slow on purpose: hash each password once


@pytest.fixture
def make_user(rollback_session: Session) -> Callable[..., User]:
    def _make(
        *,
        email: str | None = None,
        password: str = TEST_PASSWORD,
        full_name: str = "Existing User",
        is_active: bool = True,
        password_hash: str | None = None,
    ) -> User:
        user = User(
            full_name=full_name,
            email=(email or f"user-{uuid.uuid4().hex}@example.com").lower(),
            password_hash=password_hash or _hash_for(password),
            is_active=is_active,
        )
        rollback_session.add(user)
        rollback_session.commit()
        return user

    return _make


@pytest.fixture
def make_session(rollback_session: Session) -> Callable[..., str]:
    def _make(
        user: User, *, token: str | None = None, expires_at: datetime | None = None
    ) -> str:
        raw_token = token or generate_session_token()
        rollback_session.add(
            AuthSession(
                user_id=user.id,
                token_hash=hash_token(raw_token),
                expires_at=expires_at or datetime.now(timezone.utc) + timedelta(days=7),
            )
        )
        rollback_session.commit()
        return raw_token

    return _make