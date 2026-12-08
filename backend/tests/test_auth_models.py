"""Tests for the users / auth_sessions models.

The first group needs no database (metadata checks). The second group is marked
`integration`: it runs against your real PostgreSQL after 'alembic upgrade head',
inside a transaction that is always rolled back, so no data is left behind.
It is SKIPPED if PostgreSQL is unreachable.

Constraint violations are verified by their PostgreSQL SQLSTATE code and constraint
name, not by Python exception class. Drivers disagree on the class: pg8000 raises
IntegrityError only for unique violations (23505) and ProgrammingError for check
(23514) and foreign-key (23503) violations, while psycopg raises IntegrityError for
all of them. The SQLSTATE is the same everywhere.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db.base import Base
from app.db.session import get_engine, get_session_factory
from app.models import AuthSession, User

# PostgreSQL SQLSTATE codes (https://www.postgresql.org/docs/current/errcodes-appendix.html)
FOREIGN_KEY_VIOLATION = "23503"
UNIQUE_VIOLATION = "23505"
CHECK_VIOLATION = "23514"


def _sqlstate(error: DBAPIError) -> str | None:
    """Extract the PostgreSQL SQLSTATE from a SQLAlchemy-wrapped driver error.

    * psycopg 3:  orig.sqlstate
    * psycopg 2:  orig.pgcode
    * pg8000:     orig.args[0] is a dict of error fields; "C" holds the SQLSTATE
    """
    orig = getattr(error, "orig", error)
    for attribute in ("sqlstate", "pgcode"):
        value = getattr(orig, attribute, None)
        if value:
            return str(value)
    args = getattr(orig, "args", ())
    if args and isinstance(args[0], dict):
        code = args[0].get("C")
        return str(code) if code else None
    return None


def _assert_constraint_violation(excinfo, sqlstate: str, constraint_name: str) -> None:
    """The error must carry the expected SQLSTATE AND name the expected constraint."""
    error = excinfo.value
    assert _sqlstate(error) == sqlstate, (
        f"expected SQLSTATE {sqlstate}, got {_sqlstate(error)}: {error}"
    )
    assert constraint_name in str(error), (
        f"expected constraint {constraint_name!r} in error: {error}"
    )


# ------------------------------------------------------------------ metadata (no DB)

def test_models_are_registered_on_the_shared_base():
    assert {"users", "auth_sessions"} <= set(Base.metadata.tables)


def test_users_table_columns():
    columns = set(Base.metadata.tables["users"].columns.keys())
    assert columns == {
        "id", "full_name", "email", "password_hash", "is_active",
        "failed_login_attempts", "locked_until", "last_login_at",
        "created_at", "updated_at",
    }


def test_auth_sessions_table_columns():
    columns = set(Base.metadata.tables["auth_sessions"].columns.keys())
    assert columns == {
        "id", "user_id", "token_hash", "created_at", "expires_at",
        "last_seen_at", "user_agent", "ip_address",
    }


def test_users_table_has_no_plain_password_column():
    assert "password" not in Base.metadata.tables["users"].columns


# ------------------------------------------------------------------ database

@pytest.fixture
def session():
    try:
        with get_engine().connect():
            pass
    except (DBAPIError, OSError):
        pytest.skip("PostgreSQL not reachable. Run: docker compose up -d postgres")
    db = get_session_factory()()
    try:
        yield db
    finally:
        db.rollback()  # nothing in these tests is ever committed
        db.close()


def _new_user(email: str | None = None) -> User:
    return User(
        full_name="Model Test",
        email=email or f"model-test-{uuid.uuid4().hex}@example.com",
        password_hash="not-a-real-hash",
    )


def _new_auth_session(user_id, token_hash: str | None = None) -> AuthSession:
    return AuthSession(
        user_id=user_id,
        token_hash=token_hash or uuid.uuid4().hex + uuid.uuid4().hex,
        expires_at=datetime.now(timezone.utc) + timedelta(days=7),
    )


@pytest.mark.integration
def test_user_gets_id_and_database_defaults(session):
    user = _new_user()
    session.add(user)
    session.flush()
    assert isinstance(user.id, uuid.UUID)
    assert user.is_active is True
    assert user.failed_login_attempts == 0
    assert user.locked_until is None
    assert user.created_at is not None


@pytest.mark.integration
def test_duplicate_email_is_rejected(session):
    email = f"dup-{uuid.uuid4().hex}@example.com"
    session.add(_new_user(email))
    session.flush()
    with pytest.raises(DBAPIError) as excinfo:
        with session.begin_nested():
            session.add(_new_user(email))
            session.flush()
    _assert_constraint_violation(excinfo, UNIQUE_VIOLATION, "uq_users_email")


@pytest.mark.integration
def test_uppercase_email_is_rejected_by_the_database(session):
    with pytest.raises(DBAPIError) as excinfo:
        with session.begin_nested():
            session.add(_new_user(f"UPPER-{uuid.uuid4().hex}@example.com"))
            session.flush()
    _assert_constraint_violation(excinfo, CHECK_VIOLATION, "ck_users_email_lowercase")


@pytest.mark.integration
def test_session_row_can_be_stored_and_linked_to_user(session):
    user = _new_user()
    session.add(user)
    session.flush()
    auth_session = _new_auth_session(user.id)
    session.add(auth_session)
    session.flush()
    assert auth_session.id is not None
    assert auth_session.user_id == user.id
    assert auth_session.last_seen_at is not None


@pytest.mark.integration
def test_duplicate_token_hash_is_rejected(session):
    user = _new_user()
    session.add(user)
    session.flush()
    token_hash = "a" * 64
    session.add(_new_auth_session(user.id, token_hash))
    session.flush()
    with pytest.raises(DBAPIError) as excinfo:
        with session.begin_nested():
            session.add(_new_auth_session(user.id, token_hash))
            session.flush()
    _assert_constraint_violation(excinfo, UNIQUE_VIOLATION, "uq_auth_sessions_token_hash")


@pytest.mark.integration
def test_session_for_missing_user_is_rejected(session):
    with pytest.raises(DBAPIError) as excinfo:
        with session.begin_nested():
            session.add(_new_auth_session(uuid.uuid4()))
            session.flush()
    _assert_constraint_violation(
        excinfo, FOREIGN_KEY_VIOLATION, "fk_auth_sessions_user_id_users"
    )


@pytest.mark.integration
def test_deleting_a_user_cascades_to_their_sessions_in_the_database(session):
    user = _new_user()
    session.add(user)
    session.flush()
    session.add(_new_auth_session(user.id))
    session.flush()

    session.execute(text("DELETE FROM users WHERE id = CAST(:id AS uuid)"), {"id": str(user.id)})
    remaining = session.execute(
        text("SELECT count(*) FROM auth_sessions WHERE user_id = CAST(:id AS uuid)"),
        {"id": str(user.id)},
    ).scalar_one()
    assert remaining == 0