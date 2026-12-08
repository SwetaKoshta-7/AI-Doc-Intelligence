"""Tests for POST /api/auth/register. Run against PostgreSQL inside a rolled-back transaction."""

import hashlib
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app.core.security import generate_csrf_token, hash_token, verify_password
from app.models import AuthSession, User
from app.services import auth_service

pytestmark = pytest.mark.integration

URL = "/api/auth/register"
PASSWORD = "Tr0ub4dor&3-horse"
SESSION_COOKIE = "documind_session"
CSRF_COOKIE = "csrf_token"
EMAIL_TAKEN = {"detail": "An account with this email already exists."}


def unique_email() -> str:
    return f"alex-{uuid.uuid4().hex}@example.com"


def payload(**overrides) -> dict:
    body = {"full_name": "Alex User", "email": unique_email(), "password": PASSWORD}
    body.update(overrides)
    return body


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


def user_by_email(db, email: str):
    db.expire_all()
    return db.scalar(select(User).where(User.email == email))


def count_users(db, email: str | None = None) -> int:
    db.expire_all()
    query = select(func.count()).select_from(User)
    if email is not None:
        query = query.where(User.email == email)
    return db.scalar(query)


def find_session(db, token: str):
    db.expire_all()
    return db.scalar(select(AuthSession).where(AuthSession.token_hash == hash_token(token)))


def count_sessions_of(db, user_id) -> int:
    db.expire_all()
    return db.scalar(
        select(func.count()).select_from(AuthSession).where(AuthSession.user_id == user_id)
    )


# ------------------------------------------------------------------ success


def test_register_returns_201_with_the_agreed_body_only(auth_client, rollback_session):
    body = payload()
    response = auth_client.post(URL, json=body)

    assert response.status_code == 201
    data = response.json()
    assert set(data) == {"user"}
    assert set(data["user"]) == {"id", "full_name", "email"}
    uuid.UUID(data["user"]["id"])  # raises if it is not a UUID
    assert data["user"]["full_name"] == "Alex User"
    assert data["user"]["email"] == body["email"]
    assert response.headers["cache-control"] == "no-store"

    token = cookies_of(response)[SESSION_COOKIE]["value"]
    user = user_by_email(rollback_session, body["email"])
    # Nothing secret may appear in the response.
    for secret in (PASSWORD, user.password_hash, "argon2", token):
        assert secret not in response.text


def test_register_normalises_input_and_stores_an_argon2id_hash(auth_client, rollback_session):
    local = f"Alex.{uuid.uuid4().hex}"
    response = auth_client.post(
        URL, json=payload(full_name="  Alex User  ", email=f"  {local}@Example.COM ")
    )

    expected_email = f"{local}@example.com".lower()
    assert response.status_code == 201
    assert response.json()["user"]["email"] == expected_email
    assert response.json()["user"]["full_name"] == "Alex User"

    user = user_by_email(rollback_session, expected_email)
    assert user.password_hash.startswith("$argon2id$")
    assert PASSWORD not in user.password_hash
    assert verify_password(PASSWORD, user.password_hash) is True
    assert user.is_active is True
    assert user.failed_login_attempts == 0


def test_register_stores_only_the_token_hash_with_a_seven_day_expiry(auth_client, rollback_session):
    body = payload()
    response = auth_client.post(URL, json=body)
    token = cookies_of(response)[SESSION_COOKIE]["value"]
    user = user_by_email(rollback_session, body["email"])

    row = find_session(rollback_session, token)
    assert row is not None
    assert row.user_id == user.id
    assert row.token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert row.token_hash != token

    # The raw token must not be stored anywhere in the table.
    leaked = rollback_session.scalar(
        select(func.count()).select_from(AuthSession).where(AuthSession.token_hash == token)
    )
    assert leaked == 0

    expected_expiry = datetime.now(timezone.utc) + timedelta(days=7)
    assert abs((row.expires_at - expected_expiry).total_seconds()) < 120
    assert count_sessions_of(rollback_session, user.id) == 1


def test_register_sets_session_and_csrf_cookies(auth_client, auth_settings):
    response = auth_client.post(URL, json=payload())
    cookies = cookies_of(response)
    assert set(cookies) == {SESSION_COOKIE, CSRF_COOKIE}

    session_cookie = cookies[SESSION_COOKIE]
    assert "httponly" in session_cookie["attrs"]
    assert session_cookie["attrs"]["samesite"].lower() == "lax"
    assert session_cookie["attrs"]["path"] == "/"
    assert session_cookie["attrs"]["max-age"] == str(7 * 24 * 3600)
    assert "secure" not in session_cookie["attrs"]  # development: plain http
    assert "domain" not in session_cookie["attrs"]
    assert len(session_cookie["value"]) >= 40

    csrf_cookie = cookies[CSRF_COOKIE]
    assert "httponly" not in csrf_cookie["attrs"]  # JavaScript must be able to read it
    assert csrf_cookie["attrs"]["samesite"].lower() == "lax"
    assert csrf_cookie["attrs"]["path"] == "/"
    assert csrf_cookie["attrs"]["max-age"] == str(7 * 24 * 3600)
    assert csrf_cookie["value"] == generate_csrf_token(
        session_cookie["value"], auth_settings.secret_key
    )


def test_register_cookies_follow_secure_and_samesite_settings(auth_client_factory, auth_settings):
    strict_secure = auth_settings.model_copy(
        update={"cookie_secure": True, "cookie_samesite": "strict"}
    )
    response = auth_client_factory(strict_secure).post(URL, json=payload())
    assert response.status_code == 201
    for cookie in cookies_of(response).values():
        assert "secure" in cookie["attrs"]
        assert cookie["attrs"]["samesite"].lower() == "strict"


def test_register_accepts_a_non_english_name(auth_client):
    response = auth_client.post(URL, json=payload(full_name="Zoë O'Brien-Müller 山田"))
    assert response.status_code == 201
    assert response.json()["user"]["full_name"] == "Zoë O'Brien-Müller 山田"


# ------------------------------------------------------------------ validation


@pytest.mark.parametrize("password,message", [
    ("short1", "Password must contain at least 8 characters."),
    ("password123", "This password is too common. Choose a less predictable one."),
    ("          ", "Password cannot consist only of spaces."),
    ("a1" * 65, "Password must not be longer than 128 characters."),
])
def test_weak_password_returns_422_without_echo(auth_client, rollback_session, password, message):
    before = count_users(rollback_session)
    response = auth_client.post(URL, json=payload(password=password))

    assert response.status_code == 422
    body = response.json()
    assert body["detail"] == message
    assert body["errors"] == [{"field": "password", "message": message}]
    if password.strip():
        assert password not in response.text
    assert "set-cookie" not in response.headers
    assert count_users(rollback_session) == before


@pytest.mark.parametrize("use_full_email", [True, False])
def test_password_equal_to_email_or_its_local_part_is_rejected(auth_client, use_full_email):
    local = f"alex{uuid.uuid4().hex}"
    email = f"{local}@example.com"
    response = auth_client.post(
        URL, json=payload(email=email, password=email if use_full_email else local)
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "Password must not be the same as your email address."


@pytest.mark.parametrize("field,value,message", [
    ("email", "not-an-email", "Enter a valid email address."),
    ("full_name", "   ", "Full name is required."),
    ("full_name", "Alex\nUser", "Full name contains invalid characters."),
    ("full_name", "A" * 121, "Full name must be at most 120 characters long."),
])
def test_invalid_field_returns_422_without_echo(auth_client, rollback_session, field, value, message):
    before = count_users(rollback_session)
    response = auth_client.post(URL, json=payload(**{field: value}))

    assert response.status_code == 422
    body = response.json()
    assert body["detail"] == message
    assert body["errors"][0]["field"] == field
    if value.strip():
        assert value.strip() not in response.text
    assert count_users(rollback_session) == before


@pytest.mark.parametrize("missing", ["full_name", "email", "password"])
def test_missing_field_returns_422(auth_client, missing):
    body = payload()
    del body[missing]
    response = auth_client.post(URL, json=body)
    assert response.status_code == 422
    assert response.json()["detail"] == f"Field '{missing}' is required."


# ------------------------------------------------------------------ duplicates


@pytest.mark.parametrize("variant", [
    lambda email: email,
    lambda email: email.upper(),
    lambda email: f"  {email}  ",
])
def test_duplicate_email_returns_409_in_any_letter_case(auth_client, make_user, rollback_session, variant):
    existing = make_user()
    email = existing.email
    user_id = existing.id
    before = count_users(rollback_session)

    response = auth_client.post(URL, json=payload(email=variant(email)))

    assert response.status_code == 409
    assert response.json() == EMAIL_TAKEN
    assert "set-cookie" not in response.headers
    assert count_users(rollback_session) == before
    assert count_sessions_of(rollback_session, user_id) == 0


# ------------------------------------------------------------------ atomicity


def test_duplicate_found_by_precheck_keeps_the_presented_session(auth_client, make_user, make_session, rollback_session):
    existing = make_user()
    email = existing.email
    token = make_session(existing)

    response = auth_client.post(URL, json=payload(email=email), headers=cookie_header(token))

    assert response.status_code == 409
    assert find_session(rollback_session, token) is not None  # 409 must not log anyone out


def test_race_on_the_unique_constraint_returns_409_and_changes_nothing(
    auth_client, make_user, make_session, rollback_session, monkeypatch
):
    existing = make_user()
    email, user_id = existing.email, existing.id
    token = make_session(existing)
    # Simulate two registrations passing the pre-check together: the pre-check misses,
    # so the INSERT itself hits the real unique constraint (SQLSTATE 23505).
    monkeypatch.setattr(auth_service, "_email_exists", lambda db, address: False)

    response = auth_client.post(URL, json=payload(email=email), headers=cookie_header(token))

    assert response.status_code == 409
    assert response.json() == EMAIL_TAKEN
    assert "set-cookie" not in response.headers
    assert count_users(rollback_session, email) == 1
    assert count_sessions_of(rollback_session, user_id) == 1  # only the original one
    assert find_session(rollback_session, token) is not None


def test_failure_after_the_user_insert_rolls_everything_back(
    auth_client, make_user, make_session, rollback_session, monkeypatch
):
    existing = make_user()
    token = make_session(existing)
    body = payload()

    def explode(*args, **kwargs):
        raise RuntimeError("simulated failure while creating the session")

    monkeypatch.setattr(auth_service, "_create_session", explode)

    response = auth_client.post(URL, json=body, headers=cookie_header(token))

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error."}
    assert "set-cookie" not in response.headers  # no cookie for a session that does not exist
    assert count_users(rollback_session, body["email"]) == 0  # the user insert was undone
    assert find_session(rollback_session, token) is not None  # the old session survived


def test_success_revokes_only_the_presented_session(auth_client, make_user, make_session, rollback_session):
    other_user = make_user()
    presented = make_session(other_user)
    untouched = make_session(other_user)  # the same person's session on another device
    body = payload()

    response = auth_client.post(URL, json=body, headers=cookie_header(presented))

    assert response.status_code == 201
    new_token = cookies_of(response)[SESSION_COOKIE]["value"]
    assert new_token != presented
    assert find_session(rollback_session, presented) is None
    assert find_session(rollback_session, untouched) is not None
    new_user = user_by_email(rollback_session, body["email"])
    assert find_session(rollback_session, new_token).user_id == new_user.id


def test_garbage_session_cookie_is_ignored(auth_client):
    response = auth_client.post(URL, json=payload(), headers=cookie_header("not-a-real-token"))
    assert response.status_code == 201
    response = auth_client.post(URL, json=payload(), headers=cookie_header("x" * 5000))
    assert response.status_code == 201


# ------------------------------------------------------------------ Origin protection


def test_register_without_origin_or_referer_is_rejected(auth_client_factory, rollback_session):
    body = payload()
    response = auth_client_factory(send_origin=False).post(URL, json=body)
    assert response.status_code == 403
    assert response.json() == {"detail": "Missing Origin or Referer header."}
    assert count_users(rollback_session, body["email"]) == 0


def test_register_from_a_foreign_origin_is_rejected(auth_client, rollback_session):
    body = payload()
    response = auth_client.post(URL, json=body, headers={"Origin": "http://evil.example"})
    assert response.status_code == 403
    assert response.json() == {"detail": "Origin not allowed."}
    assert "set-cookie" not in response.headers
    assert count_users(rollback_session, body["email"]) == 0