"""Tests for POST /api/auth/logout. Run against PostgreSQL inside a rolled-back transaction."""

import uuid

import pytest
from sqlalchemy import func, select

from app.core.security import hash_token
from app.db.session import get_db
from app.models import AuthSession, User
from app.services import auth_service

pytestmark = pytest.mark.integration

LOGOUT = "/api/auth/logout"
ME = "/api/auth/me"
REGISTER = "/api/auth/register"
LOGIN = "/api/auth/login"
SESSION_COOKIE = "documind_session"
CSRF_COOKIE = "csrf_token"
PASSWORD = "Tr0ub4dor&3-horse"
NOT_AUTHENTICATED = {"detail": "Not authenticated."}


def cookie_header(value: str) -> dict:
    return {"Cookie": f"{SESSION_COOKIE}={value}"}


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


def session_token_from(response) -> str:
    return cookies_of(response)[SESSION_COOKIE]["value"]


def assert_no_store(response) -> None:
    assert response.headers.get_list("cache-control") == ["no-store"]


def assert_cookie_expired(cookie: dict) -> None:
    assert cookie["value"] in ("", '""')
    assert cookie["attrs"]["max-age"] == "0"
    assert "expires" in cookie["attrs"]


def session_exists(db, token: str) -> bool:
    db.expire_all()
    return db.scalar(
        select(func.count()).select_from(AuthSession).where(AuthSession.token_hash == hash_token(token))
    ) == 1


def count_sessions_of(db, user_id) -> int:
    db.expire_all()
    return db.scalar(
        select(func.count()).select_from(AuthSession).where(AuthSession.user_id == user_id)
    )


def count_all_sessions(db) -> int:
    db.expire_all()
    return db.scalar(select(func.count()).select_from(AuthSession))


# ------------------------------------------------------------------ success


def test_logout_returns_204_with_an_empty_body_and_revokes_the_session(
    auth_client, make_user, make_session, rollback_session
):
    user = make_user()
    token = make_session(user)
    assert session_exists(rollback_session, token)

    response = auth_client.post(LOGOUT, headers=cookie_header(token))

    assert response.status_code == 204
    assert response.content == b""
    assert response.text == ""
    assert not session_exists(rollback_session, token)  # really gone from PostgreSQL


def test_me_returns_401_after_logout(auth_client, make_user, make_session):
    user = make_user()
    token = make_session(user)
    assert auth_client.get(ME, headers=cookie_header(token)).status_code == 200

    assert auth_client.post(LOGOUT, headers=cookie_header(token)).status_code == 204

    after = auth_client.get(ME, headers=cookie_header(token))
    assert after.status_code == 401
    assert after.json() == NOT_AUTHENTICATED


def test_full_flow_register_me_logout_me(auth_client):
    registered = auth_client.post(
        REGISTER,
        json={"full_name": "Flow User", "email": f"flow-{uuid.uuid4().hex}@example.com", "password": PASSWORD},
    )
    assert registered.status_code == 201
    token = session_token_from(registered)
    auth_client.cookies.clear()  # use only the explicit headers below

    assert auth_client.get(ME, headers=cookie_header(token)).status_code == 200
    assert auth_client.post(LOGOUT, headers=cookie_header(token)).status_code == 204
    assert auth_client.get(ME, headers=cookie_header(token)).status_code == 401


# ------------------------------------------------------------------ only the presented session


def test_other_sessions_of_the_same_user_stay_valid(auth_client, make_user, make_session, rollback_session):
    user = make_user()
    user_id = user.id
    presented = make_session(user)
    other_device = make_session(user)

    assert auth_client.post(LOGOUT, headers=cookie_header(presented)).status_code == 204

    assert not session_exists(rollback_session, presented)
    assert session_exists(rollback_session, other_device)
    assert count_sessions_of(rollback_session, user_id) == 1
    assert auth_client.get(ME, headers=cookie_header(other_device)).status_code == 200
    assert auth_client.get(ME, headers=cookie_header(presented)).status_code == 401


def test_other_users_sessions_are_untouched(auth_client, make_user, make_session, rollback_session):
    alice, bob = make_user(), make_user()
    alice_token, bob_token = make_session(alice), make_session(bob)

    assert auth_client.post(LOGOUT, headers=cookie_header(alice_token)).status_code == 204

    assert not session_exists(rollback_session, alice_token)
    assert session_exists(rollback_session, bob_token)
    assert auth_client.get(ME, headers=cookie_header(bob_token)).status_code == 200


def test_logout_does_not_delete_the_user(auth_client, make_user, make_session, rollback_session):
    user = make_user()
    user_id = user.id
    token = make_session(user)
    auth_client.post(LOGOUT, headers=cookie_header(token))
    rollback_session.expire_all()
    assert rollback_session.get(User, user_id) is not None


# ------------------------------------------------------------------ idempotence


@pytest.mark.parametrize("cookie_value", [
    pytest.param(None, id="no-cookie"),
    pytest.param("", id="empty-cookie"),
    pytest.param("not-a-real-token", id="garbage-token"),
    pytest.param("x" * 600, id="over-long-token"),
    pytest.param("a" * 43, id="well-formed-but-unknown-token"),
])
def test_logout_without_a_usable_session_is_still_204(auth_client, cookie_value):
    headers = {} if cookie_value is None else cookie_header(cookie_value)
    response = auth_client.post(LOGOUT, headers=headers)

    assert response.status_code == 204
    assert response.content == b""
    cookies = cookies_of(response)
    assert set(cookies) == {SESSION_COOKIE, CSRF_COOKIE}  # cookies are cleared regardless
    assert_cookie_expired(cookies[SESSION_COOKIE])
    assert_cookie_expired(cookies[CSRF_COOKIE])


def test_repeated_logout_is_204_every_time(auth_client, make_user, make_session, rollback_session):
    user = make_user()
    token = make_session(user)

    statuses = [auth_client.post(LOGOUT, headers=cookie_header(token)).status_code for _ in range(3)]

    assert statuses == [204, 204, 204]
    assert not session_exists(rollback_session, token)


def test_logout_of_an_already_revoked_session_is_204(auth_client, make_user, make_session):
    user = make_user()
    token = make_session(user)
    assert auth_client.post(LOGOUT, headers=cookie_header(token)).status_code == 204
    assert auth_client.get(ME, headers=cookie_header(token)).status_code == 401
    assert auth_client.post(LOGOUT, headers=cookie_header(token)).status_code == 204


def test_logout_with_an_unknown_token_deletes_nothing(auth_client, make_user, make_session, rollback_session):
    user = make_user()
    make_session(user)
    before = count_all_sessions(rollback_session)

    assert auth_client.post(LOGOUT, headers=cookie_header("a" * 43)).status_code == 204
    assert auth_client.post(LOGOUT).status_code == 204

    assert count_all_sessions(rollback_session) == before


# ------------------------------------------------------------------ cookies


def test_logout_clears_both_cookies(auth_client, make_user, make_session):
    user = make_user()
    token = make_session(user)

    response = auth_client.post(LOGOUT, headers=cookie_header(token))

    cookies = cookies_of(response)
    assert set(cookies) == {SESSION_COOKIE, CSRF_COOKIE}
    assert_cookie_expired(cookies[SESSION_COOKIE])
    assert_cookie_expired(cookies[CSRF_COOKIE])
    assert "httponly" in cookies[SESSION_COOKIE]["attrs"]
    assert "httponly" not in cookies[CSRF_COOKIE]["attrs"]
    assert token not in response.text
    assert token not in "".join(response.headers.get_list("set-cookie"))


@pytest.mark.parametrize("secure,samesite", [(False, "lax"), (True, "strict"), (True, "lax")])
def test_clearing_attributes_match_the_original_cookies(
    auth_client_factory, auth_settings, make_user, secure, samesite
):
    settings = auth_settings.model_copy(update={"cookie_secure": secure, "cookie_samesite": samesite})
    client = auth_client_factory(settings)
    user = make_user(password=PASSWORD)

    login = client.post(LOGIN, json={"email": user.email, "password": PASSWORD})
    assert login.status_code == 200
    originals = cookies_of(login)
    token = originals[SESSION_COOKIE]["value"]

    logout = client.post(LOGOUT, headers=cookie_header(token))
    assert logout.status_code == 204
    cleared = cookies_of(logout)

    for name in (SESSION_COOKIE, CSRF_COOKIE):
        original, clearing = originals[name]["attrs"], cleared[name]["attrs"]
        assert clearing["path"] == original["path"] == "/"
        assert clearing["samesite"].lower() == original["samesite"].lower() == samesite
        assert ("secure" in clearing) == ("secure" in original) == secure
        assert ("httponly" in clearing) == ("httponly" in original)
        assert "domain" not in clearing and "domain" not in original
        assert_cookie_expired(cleared[name])


# ------------------------------------------------------------------ no-store


def test_204_has_no_store(auth_client, make_user, make_session):
    user = make_user()
    token = make_session(user)
    assert_no_store(auth_client.post(LOGOUT, headers=cookie_header(token)))
    assert_no_store(auth_client.post(LOGOUT))


# ------------------------------------------------------------------ Origin / Referer protection


def test_logout_without_origin_or_referer_is_rejected_and_keeps_the_session(
    auth_client_factory, make_user, make_session, rollback_session
):
    user = make_user()
    token = make_session(user)
    client = auth_client_factory(send_origin=False)

    response = client.post(LOGOUT, headers=cookie_header(token))

    assert response.status_code == 403
    assert response.json() == {"detail": "Missing Origin or Referer header."}
    assert "set-cookie" not in response.headers
    assert session_exists(rollback_session, token)
    assert_no_store(response)


def test_logout_from_a_foreign_origin_is_rejected_and_keeps_the_session(
    auth_client, make_user, make_session, rollback_session
):
    user = make_user()
    token = make_session(user)
    headers = {**cookie_header(token), "Origin": "http://evil.example"}

    response = auth_client.post(LOGOUT, headers=headers)

    assert response.status_code == 403
    assert response.json() == {"detail": "Origin not allowed."}
    assert "set-cookie" not in response.headers
    assert session_exists(rollback_session, token)
    assert_no_store(response)


def test_logout_with_a_trusted_referer_and_no_origin_is_accepted(
    auth_client_factory, make_user, make_session, rollback_session
):
    user = make_user()
    token = make_session(user)
    client = auth_client_factory(send_origin=False)

    response = client.post(
        LOGOUT, headers={**cookie_header(token), "Referer": "http://localhost:5173/documents"}
    )

    assert response.status_code == 204
    assert not session_exists(rollback_session, token)


# ------------------------------------------------------------------ database failure


def test_database_failure_gives_generic_500_and_does_not_clear_cookies(
    auth_client, make_user, make_session, rollback_session, monkeypatch
):
    user = make_user()
    token = make_session(user)

    def explode(*args, **kwargs):
        raise RuntimeError("simulated database failure LEAK-SQL")

    monkeypatch.setattr(auth_service, "_revoke_by_hash", explode)

    response = auth_client.post(LOGOUT, headers=cookie_header(token))

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error."}
    assert "set-cookie" not in response.headers  # cookies must NOT be cleared
    for leaked in ("LEAK-SQL", "RuntimeError", token, hash_token(token)):
        assert leaked not in response.text
    assert_no_store(response)
    assert session_exists(rollback_session, token)  # nothing was revoked


def test_unavailable_database_gives_generic_500_and_does_not_clear_cookies(auth_client_factory):
    client = auth_client_factory()

    def broken_db():
        raise RuntimeError("simulated outage LEAK-DB")

    client.app.dependency_overrides[get_db] = broken_db
    response = client.post(LOGOUT, headers=cookie_header("a" * 43))

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error."}
    assert "set-cookie" not in response.headers
    assert "LEAK-DB" not in response.text
    assert_no_store(response)


def test_a_failed_logout_can_be_retried_successfully(
    auth_client, make_user, make_session, rollback_session, monkeypatch
):
    user = make_user()
    token = make_session(user)
    original = auth_service._revoke_by_hash

    def explode(*args, **kwargs):
        raise RuntimeError("simulated failure")

    monkeypatch.setattr(auth_service, "_revoke_by_hash", explode)
    assert auth_client.post(LOGOUT, headers=cookie_header(token)).status_code == 500
    assert session_exists(rollback_session, token)

    monkeypatch.setattr(auth_service, "_revoke_by_hash", original)
    assert auth_client.post(LOGOUT, headers=cookie_header(token)).status_code == 204
    assert not session_exists(rollback_session, token)


# ------------------------------------------------------------------ service level


def test_revoke_session_returns_none_and_is_safe_for_unusable_tokens(rollback_session, make_user, make_session):
    user = make_user()
    token = make_session(user)
    before = count_all_sessions(rollback_session)

    for unusable in (None, "", "x" * 513, "a" * 43):
        assert auth_service.revoke_session(rollback_session, unusable) is None
    assert count_all_sessions(rollback_session) == before

    assert auth_service.revoke_session(rollback_session, token) is None
    assert not session_exists(rollback_session, token)


# ------------------------------------------------------------------ existing endpoints unaffected


def test_register_and_login_still_work_and_issue_working_sessions(auth_client):
    email = f"intact-{uuid.uuid4().hex}@example.com"
    registered = auth_client.post(
        REGISTER, json={"full_name": "Intact User", "email": email, "password": PASSWORD}
    )
    assert registered.status_code == 201
    assert set(cookies_of(registered)) == {SESSION_COOKIE, CSRF_COOKIE}

    logged_in = auth_client.post(LOGIN, json={"email": email, "password": PASSWORD})
    assert logged_in.status_code == 200
    token = session_token_from(logged_in)
    auth_client.cookies.clear()

    assert auth_client.get(ME, headers=cookie_header(token)).status_code == 200
    assert auth_client.post(LOGOUT, headers=cookie_header(token)).status_code == 204
    assert auth_client.get(ME, headers=cookie_header(token)).status_code == 401