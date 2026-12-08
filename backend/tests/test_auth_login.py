"""Tests for POST /api/auth/login. Run against PostgreSQL inside a rolled-back transaction."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from argon2 import PasswordHasher
from sqlalchemy import func, select

from app.core.security import generate_csrf_token, hash_token, password_needs_rehash, verify_password
from app.models import AuthSession
from app.services import auth_service

pytestmark = pytest.mark.integration

URL = "/api/auth/login"
PASSWORD = "Tr0ub4dor&3-horse"
SESSION_COOKIE = "documind_session"
CSRF_COOKIE = "csrf_token"
INVALID = {"detail": "Invalid email or password."}


def cookie_header(token: str) -> dict:
    return {"Cookie": f"{SESSION_COOKIE}={token}"}


def parse_set_cookie(header: str) -> dict:
    parts = [part.strip() for part in header.split(";")]
    name, _, value = parts[0].partition("=")
    attributes = {}
    for part in parts[1:]:
        key, _, attribute_value = part.partition("=")
        attributes[key.strip().lower()] = attribute_value.strip()
    return {"name": name, "value": value, "attrs": attributes}


def cookies_of(response) -> dict:
    parsed = [parse_set_cookie(h) for h in response.headers.get_list("set-cookie")]
    return {cookie["name"]: cookie for cookie in parsed}


def login(client, email: str, password: str, **kwargs):
    return client.post(URL, json={"email": email, "password": password}, **kwargs)


def find_session(db, token: str):
    db.expire_all()
    return db.scalar(select(AuthSession).where(AuthSession.token_hash == hash_token(token)))


def count_sessions_of(db, user_id) -> int:
    db.expire_all()
    return db.scalar(
        select(func.count()).select_from(AuthSession).where(AuthSession.user_id == user_id)
    )


# ------------------------------------------------------------------ success


def test_login_returns_200_with_the_agreed_body_and_cookies(auth_client, make_user, auth_settings):
    user = make_user(full_name="Login User", password=PASSWORD)
    response = login(auth_client, user.email, PASSWORD)

    assert response.status_code == 200
    data = response.json()
    assert set(data) == {"user"}
    assert data["user"] == {"id": str(user.id), "full_name": "Login User", "email": user.email}
    assert response.headers["cache-control"] == "no-store"

    cookies = cookies_of(response)
    assert set(cookies) == {SESSION_COOKIE, CSRF_COOKIE}
    session_cookie, csrf_cookie = cookies[SESSION_COOKIE], cookies[CSRF_COOKIE]
    assert "httponly" in session_cookie["attrs"]
    assert "httponly" not in csrf_cookie["attrs"]
    assert session_cookie["attrs"]["samesite"].lower() == "lax"
    assert session_cookie["attrs"]["path"] == "/"
    assert session_cookie["attrs"]["max-age"] == str(7 * 24 * 3600)
    assert "secure" not in session_cookie["attrs"]
    assert csrf_cookie["value"] == generate_csrf_token(
        session_cookie["value"], auth_settings.secret_key
    )


def test_login_response_never_contains_secrets(auth_client, make_user):
    user = make_user(password=PASSWORD)
    response = login(auth_client, user.email, PASSWORD)
    token = cookies_of(response)[SESSION_COOKIE]["value"]
    for secret in (PASSWORD, user.password_hash, "argon2", token):
        assert secret not in response.text


def test_login_stores_only_the_token_hash_with_a_seven_day_expiry(auth_client, make_user, rollback_session):
    user = make_user(password=PASSWORD)
    user_id = user.id
    response = login(auth_client, user.email, PASSWORD)
    token = cookies_of(response)[SESSION_COOKIE]["value"]

    row = find_session(rollback_session, token)
    assert row is not None and row.user_id == user_id
    assert row.token_hash != token
    expected_expiry = datetime.now(timezone.utc) + timedelta(days=7)
    assert abs((row.expires_at - expected_expiry).total_seconds()) < 120


def test_login_updates_last_login_and_leaves_lockout_counters_alone(auth_client, make_user, rollback_session):
    user = make_user(password=PASSWORD)
    assert user.last_login_at is None
    login(auth_client, user.email, PASSWORD)
    rollback_session.refresh(user)
    assert user.last_login_at is not None
    assert abs((datetime.now(timezone.utc) - user.last_login_at).total_seconds()) < 120
    assert user.failed_login_attempts == 0


@pytest.mark.parametrize("variant", [
    lambda email: email.upper(),
    lambda email: f"  {email}  ",
])
def test_login_email_is_case_and_whitespace_insensitive(auth_client, make_user, variant):
    user = make_user(password=PASSWORD)
    assert login(auth_client, variant(user.email), PASSWORD).status_code == 200


# ------------------------------------------------------------------ sessions


def test_each_login_issues_a_new_token(auth_client, make_user, rollback_session):
    user = make_user(password=PASSWORD)
    user_id = user.id
    first = cookies_of(login(auth_client, user.email, PASSWORD))[SESSION_COOKIE]["value"]
    auth_client.cookies.clear()
    second = cookies_of(login(auth_client, user.email, PASSWORD))[SESSION_COOKIE]["value"]
    assert first != second
    assert count_sessions_of(rollback_session, user_id) == 2  # no cookie presented: both live


def test_login_revokes_only_the_presented_session(auth_client, make_user, make_session, rollback_session):
    user = make_user(password=PASSWORD)
    presented = make_session(user)
    other_device = make_session(user)

    response = login(auth_client, user.email, PASSWORD, headers=cookie_header(presented))

    assert response.status_code == 200
    new_token = cookies_of(response)[SESSION_COOKIE]["value"]
    assert new_token != presented  # always a fresh token: no session fixation
    assert find_session(rollback_session, presented) is None
    assert find_session(rollback_session, other_device) is not None
    assert find_session(rollback_session, new_token) is not None


def test_login_purges_the_users_expired_sessions_only(auth_client, make_user, make_session, rollback_session):
    user = make_user(password=PASSWORD)
    someone_else = make_user()
    past = datetime.now(timezone.utc) - timedelta(days=1)
    expired = make_session(user, expires_at=past)
    still_valid = make_session(user)
    other_users_expired = make_session(someone_else, expires_at=past)

    assert login(auth_client, user.email, PASSWORD).status_code == 200

    assert find_session(rollback_session, expired) is None
    assert find_session(rollback_session, still_valid) is not None
    assert find_session(rollback_session, other_users_expired) is not None  # not this user's


def test_login_upgrades_a_weak_password_hash(auth_client, make_user, rollback_session):
    weak = PasswordHasher(time_cost=1, memory_cost=1024, parallelism=1).hash(PASSWORD)
    assert password_needs_rehash(weak) is True
    user = make_user(password_hash=weak)

    assert login(auth_client, user.email, PASSWORD).status_code == 200

    rollback_session.refresh(user)
    assert user.password_hash != weak
    assert user.password_hash.startswith("$argon2id$")
    assert password_needs_rehash(user.password_hash) is False
    assert verify_password(PASSWORD, user.password_hash) is True


# ------------------------------------------------------------------ failures


def test_all_failures_are_identical_401s_with_no_cookies(auth_client, make_user):
    active = make_user(password=PASSWORD)
    inactive = make_user(password=PASSWORD, is_active=False)
    responses = [
        login(auth_client, active.email, "wrong-password-123"),                 # wrong password
        login(auth_client, f"nobody-{uuid.uuid4().hex}@example.com", PASSWORD),  # unknown email
        login(auth_client, inactive.email, PASSWORD),                            # inactive account
    ]
    for response in responses:
        assert response.status_code == 401
        assert response.json() == INVALID
        assert "set-cookie" not in response.headers
    assert len({response.text for response in responses}) == 1


def test_inactive_account_creates_no_session(auth_client, make_user, rollback_session):
    inactive = make_user(password=PASSWORD, is_active=False)
    user_id = inactive.id
    login(auth_client, inactive.email, PASSWORD)
    assert count_sessions_of(rollback_session, user_id) == 0


def test_unknown_email_runs_a_dummy_verification(auth_client, make_user, monkeypatch):
    calls = []
    original = auth_service.verify_dummy_password

    def spy(password):
        calls.append(password)
        original(password)

    monkeypatch.setattr(auth_service, "verify_dummy_password", spy)

    unknown = login(auth_client, f"nobody-{uuid.uuid4().hex}@example.com", PASSWORD)
    assert unknown.status_code == 401
    assert calls == [PASSWORD]

    known = make_user(password=PASSWORD)
    wrong = login(auth_client, known.email, "wrong-password-123")
    assert wrong.status_code == 401
    assert calls == [PASSWORD]  # a known account uses the real hash, not the dummy


def test_failed_login_does_not_revoke_the_presented_session(auth_client, make_user, make_session, rollback_session):
    user = make_user(password=PASSWORD)
    token = make_session(user)
    response = login(auth_client, user.email, "wrong-password-123", headers=cookie_header(token))
    assert response.status_code == 401
    assert find_session(rollback_session, token) is not None


# ------------------------------------------------------------------ validation


def test_empty_password_returns_422(auth_client, make_user):
    user = make_user()
    response = login(auth_client, user.email, "")
    assert response.status_code == 422
    assert response.json()["detail"] == "Field 'password' must be at least 1 character long."


def test_over_long_password_returns_422_without_echo(auth_client, make_user):
    user = make_user()
    long_password = "x" * 129
    response = login(auth_client, user.email, long_password)
    assert response.status_code == 422
    assert response.json()["detail"] == "Field 'password' must be at most 128 characters long."
    assert long_password not in response.text


@pytest.mark.parametrize("missing", ["email", "password"])
def test_missing_field_returns_422(auth_client, missing):
    body = {"email": "someone@example.com", "password": PASSWORD}
    del body[missing]
    response = auth_client.post(URL, json=body)
    assert response.status_code == 422
    assert response.json()["detail"] == f"Field '{missing}' is required."


# ------------------------------------------------------------------ Origin protection


def test_login_without_origin_or_referer_is_rejected(auth_client_factory, make_user, rollback_session):
    user = make_user(password=PASSWORD)
    user_id = user.id
    response = login(auth_client_factory(send_origin=False), user.email, PASSWORD)
    assert response.status_code == 403
    assert response.json() == {"detail": "Missing Origin or Referer header."}
    assert count_sessions_of(rollback_session, user_id) == 0


def test_login_from_a_foreign_origin_is_rejected(auth_client, make_user, rollback_session):
    user = make_user(password=PASSWORD)
    user_id = user.id
    response = login(auth_client, user.email, PASSWORD, headers={"Origin": "http://evil.example"})
    assert response.status_code == 403
    assert "set-cookie" not in response.headers
    assert count_sessions_of(rollback_session, user_id) == 0