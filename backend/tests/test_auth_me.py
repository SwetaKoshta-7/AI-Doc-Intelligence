"""Tests for GET /api/auth/me. Run against PostgreSQL inside a rolled-back transaction."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, func, select, update

from app.core.security import hash_token
from app.db.session import get_db
from app.models import AuthSession, User
from app.services.auth_service import get_session_user

pytestmark = pytest.mark.integration

ME = "/api/auth/me"
REGISTER = "/api/auth/register"
LOGIN = "/api/auth/login"
SESSION_COOKIE = "documind_session"
PASSWORD = "Tr0ub4dor&3-horse"
NOT_AUTHENTICATED = {"detail": "Not authenticated."}


def cookie_header(value: str) -> dict:
    return {"Cookie": f"{SESSION_COOKIE}={value}"}


def session_token_from(response) -> str:
    for header in response.headers.get_list("set-cookie"):
        if header.startswith(f"{SESSION_COOKIE}="):
            return header.split(";", 1)[0].split("=", 1)[1]
    raise AssertionError("no session cookie in response")


def assert_no_store(response) -> None:
    assert response.headers.get_list("cache-control") == ["no-store"]


def count_sessions(db, token: str | None = None) -> int:
    db.expire_all()
    query = select(func.count()).select_from(AuthSession)
    if token is not None:
        query = query.where(AuthSession.token_hash == hash_token(token))
    return db.scalar(query)


def snapshot(db, user_id) -> dict:
    """Everything /me could possibly change, read straight from the database."""
    db.expire_all()
    sessions = db.execute(
        select(
            AuthSession.id, AuthSession.token_hash, AuthSession.expires_at,
            AuthSession.last_seen_at, AuthSession.created_at,
        )
        .where(AuthSession.user_id == user_id)
        .order_by(AuthSession.id)
    ).all()
    user = db.execute(
        select(User.updated_at, User.last_login_at, User.failed_login_attempts, User.is_active)
        .where(User.id == user_id)
    ).one()
    return {
        "sessions": [tuple(row) for row in sessions],
        "user": tuple(user),
        "total_sessions": count_sessions(db),
    }


# ------------------------------------------------------------------ success


def test_me_returns_200_with_the_agreed_body_only(auth_client, make_user, make_session):
    user = make_user(full_name="Me User")
    token = make_session(user)

    response = auth_client.get(ME, headers=cookie_header(token))

    assert response.status_code == 200
    assert response.json() == {
        "user": {"id": str(user.id), "full_name": "Me User", "email": user.email}
    }
    assert "set-cookie" not in response.headers
    assert_no_store(response)


def test_me_works_with_the_cookie_issued_by_register_and_by_login(auth_client):
    email = f"flow-{uuid.uuid4().hex}@example.com"
    registered = auth_client.post(
        REGISTER, json={"full_name": "Flow User", "email": email, "password": PASSWORD}
    )
    assert registered.status_code == 201
    register_token = session_token_from(registered)

    after_register = auth_client.get(ME, headers=cookie_header(register_token))
    assert after_register.status_code == 200
    assert after_register.json() == registered.json()

    logged_in = auth_client.post(LOGIN, json={"email": email, "password": PASSWORD})
    assert logged_in.status_code == 200
    login_token = session_token_from(logged_in)
    assert login_token != register_token

    after_login = auth_client.get(ME, headers=cookie_header(login_token))
    assert after_login.status_code == 200
    assert after_login.json() == logged_in.json()


def test_each_session_returns_its_own_user(auth_client, make_user, make_session):
    alice, bob = make_user(full_name="Alice"), make_user(full_name="Bob")
    alice_token, bob_token = make_session(alice), make_session(bob)

    assert auth_client.get(ME, headers=cookie_header(alice_token)).json()["user"]["email"] == alice.email
    assert auth_client.get(ME, headers=cookie_header(bob_token)).json()["user"]["email"] == bob.email


def test_me_does_not_require_an_origin_header(auth_client_factory, make_user, make_session):
    user = make_user()
    token = make_session(user)
    client = auth_client_factory(send_origin=False)  # GET is a safe method
    assert client.get(ME, headers=cookie_header(token)).status_code == 200


# ------------------------------------------------------------------ 401: every failure looks the same


@pytest.mark.parametrize("cookie_value", [
    pytest.param(None, id="no-cookie"),
    pytest.param("", id="empty-cookie"),
    pytest.param("not-a-real-token", id="garbage-token"),
    pytest.param("x" * 600, id="over-long-token"),
])
def test_missing_or_invalid_cookie_returns_the_generic_401(auth_client, cookie_value):
    headers = {} if cookie_value is None else cookie_header(cookie_value)
    response = auth_client.get(ME, headers=headers)

    assert response.status_code == 401
    assert response.json() == NOT_AUTHENTICATED
    assert "set-cookie" not in response.headers
    assert_no_store(response)


def test_the_stored_hash_is_not_a_valid_credential(auth_client, make_user, make_session):
    user = make_user()
    token = make_session(user)
    stolen_hash = hash_token(token)  # what a database leak would reveal

    assert auth_client.get(ME, headers=cookie_header(stolen_hash)).status_code == 401
    assert auth_client.get(ME, headers=cookie_header(token)).status_code == 200


def test_expired_session_returns_401_and_the_row_is_not_deleted(
    auth_client, make_user, make_session, rollback_session
):
    user = make_user()
    token = make_session(user, expires_at=datetime.now(timezone.utc) - timedelta(seconds=5))

    response = auth_client.get(ME, headers=cookie_header(token))

    assert response.status_code == 401
    assert response.json() == NOT_AUTHENTICATED
    assert count_sessions(rollback_session, token) == 1  # /me never deletes anything


def test_revoked_session_returns_401(auth_client, make_user, make_session, rollback_session):
    user = make_user()
    token = make_session(user)
    assert auth_client.get(ME, headers=cookie_header(token)).status_code == 200

    rollback_session.execute(
        delete(AuthSession)
        .where(AuthSession.token_hash == hash_token(token))
        .execution_options(synchronize_session=False)
    )

    response = auth_client.get(ME, headers=cookie_header(token))
    assert response.status_code == 401
    assert response.json() == NOT_AUTHENTICATED


def test_inactive_user_returns_401(auth_client, make_user, make_session):
    user = make_user(is_active=False)
    token = make_session(user)

    response = auth_client.get(ME, headers=cookie_header(token))
    assert response.status_code == 401
    assert response.json() == NOT_AUTHENTICATED


def test_user_deactivated_after_login_returns_401(auth_client, make_user, make_session, rollback_session):
    user = make_user()
    token = make_session(user)
    assert auth_client.get(ME, headers=cookie_header(token)).status_code == 200

    rollback_session.execute(
        update(User).where(User.id == user.id).values(is_active=False)
        .execution_options(synchronize_session=False)
    )

    response = auth_client.get(ME, headers=cookie_header(token))
    assert response.status_code == 401
    assert response.json() == NOT_AUTHENTICATED


def test_deleted_user_returns_401(auth_client, make_user, make_session, rollback_session):
    user = make_user()
    token = make_session(user)
    assert auth_client.get(ME, headers=cookie_header(token)).status_code == 200

    rollback_session.execute(
        delete(User).where(User.id == user.id).execution_options(synchronize_session=False)
    )

    response = auth_client.get(ME, headers=cookie_header(token))
    assert response.status_code == 401
    assert response.json() == NOT_AUTHENTICATED
    assert count_sessions(rollback_session, token) == 0  # the foreign key cascaded


def test_every_401_has_an_identical_body(auth_client, make_user, make_session):
    expired_user, inactive_user = make_user(), make_user(is_active=False)
    cookies = [
        None,
        "garbage",
        make_session(expired_user, expires_at=datetime.now(timezone.utc) - timedelta(days=1)),
        make_session(inactive_user),
    ]
    bodies = {
        auth_client.get(ME, headers={} if value is None else cookie_header(value)).text
        for value in cookies
    }
    assert len(bodies) == 1


# ------------------------------------------------------------------ read-only guarantees


def test_me_is_strictly_read_only_and_never_extends_the_expiry(
    auth_client, make_user, make_session, rollback_session
):
    user = make_user()
    expires_soon = datetime.now(timezone.utc) + timedelta(hours=1)
    token = make_session(user, expires_at=expires_soon)
    before = snapshot(rollback_session, user.id)

    for _ in range(3):
        response = auth_client.get(ME, headers=cookie_header(token))
        assert response.status_code == 200
        assert "set-cookie" not in response.headers

    after = snapshot(rollback_session, user.id)
    assert after == before  # no new session, same expires_at, same last_seen_at, same user row
    assert len(after["sessions"]) == 1


def test_failed_me_calls_change_nothing_either(auth_client, make_user, make_session, rollback_session):
    user = make_user()
    make_session(user)
    before = snapshot(rollback_session, user.id)

    assert auth_client.get(ME).status_code == 401
    assert auth_client.get(ME, headers=cookie_header("garbage")).status_code == 401

    assert snapshot(rollback_session, user.id) == before


# ------------------------------------------------------------------ no sensitive data


def test_me_response_contains_no_secrets_or_session_internals(auth_client, make_user, make_session):
    user = make_user(password=PASSWORD)
    token = make_session(user)

    response = auth_client.get(ME, headers=cookie_header(token))

    assert set(response.json()) == {"user"}
    assert set(response.json()["user"]) == {"id", "full_name", "email"}
    for secret in (token, hash_token(token), user.password_hash, "argon2", PASSWORD):
        assert secret not in response.text
    for internal in ("expires_at", "last_seen_at", "token_hash", "password_hash", "is_active"):
        assert internal not in response.text


# ------------------------------------------------------------------ no-store, errors, service


def test_cache_control_no_store_on_success_and_failure(auth_client, make_user, make_session):
    user = make_user()
    token = make_session(user)
    assert_no_store(auth_client.get(ME, headers=cookie_header(token)))
    assert_no_store(auth_client.get(ME))


def test_database_failure_is_a_generic_500_not_a_401(auth_client_factory):
    client = auth_client_factory()

    def broken_db():
        raise RuntimeError("simulated failure LEAK-DB")

    client.app.dependency_overrides[get_db] = broken_db
    response = client.get(ME, headers=cookie_header("a" * 43))

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error."}
    assert "LEAK-DB" not in response.text
    assert_no_store(response)


def test_service_expiry_is_strict_and_uses_the_supplied_time(rollback_session, make_user, make_session):
    user = make_user()
    user_id = user.id
    expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
    token = make_session(user, expires_at=expires_at)

    found = get_session_user(rollback_session, token, expires_at - timedelta(minutes=1))
    assert found is not None and found.id == user_id
    assert get_session_user(rollback_session, token, expires_at) is None  # exactly at expiry
    assert get_session_user(rollback_session, token, expires_at + timedelta(minutes=1)) is None


@pytest.mark.parametrize("token", [None, "", "x" * 513])
def test_service_returns_none_for_unusable_tokens(rollback_session, token):
    assert get_session_user(rollback_session, token, datetime.now(timezone.utc)) is None