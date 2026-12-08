"""Cache-Control: no-store on EVERY /api/auth/* response, successful or not.

Groups:
1. is_auth_path unit tests                          (no database)
2. responses produced BEFORE or outside the handler (no database): Origin 403,
   validation 422, 404, 405, CORS preflight, and 500s
3. handler-level outcomes: 201, 200, 401, 409 and a real 500 (integration)
"""

import uuid

import pytest
from fastapi.testclient import TestClient

from app.core.cache_control import is_auth_path
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.main import create_app
from app.services import auth_service

ORIGIN = "http://localhost:5173"
PASSWORD = "Tr0ub4dor&3-horse"
REGISTER = "/api/auth/register"
LOGIN = "/api/auth/login"


def assert_no_store(response) -> None:
    """Exactly one Cache-Control header, with the value no-store."""
    assert response.headers.get_list("cache-control") == ["no-store"]


def assert_no_cache_control(response) -> None:
    assert response.headers.get_list("cache-control") == []


# ------------------------------------------------------------------ 1. path rule


@pytest.mark.parametrize("path", [
    "/api/auth", "/api/auth/", "/api/auth/login", "/api/auth/register",
    "/api/auth/me", "/api/auth/logout", "/api/auth/anything/else",
])
def test_auth_paths_are_matched(path):
    assert is_auth_path(path) is True


@pytest.mark.parametrize("path", [
    "/", "/api", "/api/health", "/api/health/ready", "/api/authentic",
    "/api/auth-other", "/api/documents", "/auth/login", "/docs",
])
def test_other_paths_are_not_matched(path):
    assert is_auth_path(path) is False


# ------------------------------------------------------------------ 2. no database needed


@pytest.fixture
def plain_client():
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, cors_origins=ORIGIN)

    @app.get("/api/auth/_test/boom")
    def auth_boom():
        raise RuntimeError("secret internal detail LEAK-AUTH-ROUTE")

    @app.get("/api/_test/boom")
    def other_boom():
        raise RuntimeError("secret internal detail LEAK-OTHER-ROUTE")

    # No default Origin header: each test decides what to send.
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def test_origin_rejection_403_has_no_store_and_unchanged_body(plain_client):
    response = plain_client.post(
        LOGIN, json={"email": "a@example.com", "password": "x"},
        headers={"Origin": "http://evil.example"},
    )
    assert response.status_code == 403
    assert response.json() == {"detail": "Origin not allowed."}
    assert_no_store(response)


def test_missing_origin_403_has_no_store_and_unchanged_body(plain_client):
    response = plain_client.post(LOGIN, json={"email": "a@example.com", "password": "x"})
    assert response.status_code == 403
    assert response.json() == {"detail": "Missing Origin or Referer header."}
    assert_no_store(response)


def test_validation_422_has_no_store_and_unchanged_body(plain_client):
    response = plain_client.post(LOGIN, json={}, headers={"Origin": ORIGIN})
    assert response.status_code == 422
    body = response.json()
    assert body["detail"] == "Field 'email' is required."
    assert {error["field"] for error in body["errors"]} == {"email", "password"}
    assert_no_store(response)


def test_malformed_json_422_has_no_store(plain_client):
    response = plain_client.post(
        REGISTER, content='{"password": "LEAK-PW", ',
        headers={"Origin": ORIGIN, "Content-Type": "application/json"},
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "Request body is not valid JSON."
    assert "LEAK-PW" not in response.text
    assert_no_store(response)


def test_unknown_auth_route_404_has_no_store(plain_client):
    response = plain_client.get("/api/auth/does-not-exist")
    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}
    assert_no_store(response)


def test_wrong_method_405_has_no_store_and_keeps_allow_header(plain_client):
    response = plain_client.get(LOGIN)
    assert response.status_code == 405
    assert response.json() == {"detail": "Method Not Allowed"}
    assert "POST" in response.headers["allow"]
    assert_no_store(response)


def test_cors_headers_and_no_store_coexist_on_an_error_response(plain_client):
    response = plain_client.post(LOGIN, json={}, headers={"Origin": ORIGIN})
    assert response.status_code == 422
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert response.headers["access-control-allow-credentials"] == "true"
    assert_no_store(response)


def test_cors_preflight_still_works_and_has_no_store(plain_client):
    response = plain_client.options(
        LOGIN,
        headers={
            "Origin": ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert_no_store(response)


def test_500_from_a_failing_dependency_has_no_store_and_a_generic_body(plain_client):
    # The failure happens BEFORE the route handler runs.
    def broken_db():
        raise RuntimeError("simulated failure LEAK-DB")

    plain_client.app.dependency_overrides[get_db] = broken_db
    response = plain_client.post(
        LOGIN, json={"email": "a@example.com", "password": "x"}, headers={"Origin": ORIGIN}
    )
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error."}
    assert "LEAK-DB" not in response.text
    assert "set-cookie" not in response.headers
    assert_no_store(response)


def test_500_raised_inside_a_route_under_auth_has_no_store(plain_client):
    response = plain_client.get("/api/auth/_test/boom")
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error."}
    assert "LEAK-AUTH-ROUTE" not in response.text
    assert_no_store(response)


def test_500_outside_auth_paths_does_not_get_the_header(plain_client):
    response = plain_client.get("/api/_test/boom")
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error."}
    assert_no_cache_control(response)


def test_non_auth_responses_are_left_alone(plain_client):
    assert_no_cache_control(plain_client.get("/api/health"))
    not_found = plain_client.get("/api/does-not-exist")
    assert not_found.status_code == 404
    assert_no_cache_control(not_found)


# ------------------------------------------------------------------ 3. handler outcomes (database)


@pytest.mark.integration
def test_register_201_has_no_store(auth_client):
    response = auth_client.post(
        REGISTER,
        json={"full_name": "Alex User", "email": f"alex-{uuid.uuid4().hex}@example.com", "password": PASSWORD},
    )
    assert response.status_code == 201
    assert_no_store(response)


@pytest.mark.integration
def test_login_200_has_no_store(auth_client, make_user):
    user = make_user(password=PASSWORD)
    response = auth_client.post(LOGIN, json={"email": user.email, "password": PASSWORD})
    assert response.status_code == 200
    assert_no_store(response)


@pytest.mark.integration
def test_login_401_has_no_store_and_unchanged_body(auth_client):
    response = auth_client.post(
        LOGIN, json={"email": f"nobody-{uuid.uuid4().hex}@example.com", "password": PASSWORD}
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password."}
    assert_no_store(response)


@pytest.mark.integration
def test_register_409_has_no_store_and_unchanged_body(auth_client, make_user):
    existing = make_user()
    response = auth_client.post(
        REGISTER,
        json={"full_name": "Alex User", "email": existing.email, "password": PASSWORD},
    )
    assert response.status_code == 409
    assert response.json() == {"detail": "An account with this email already exists."}
    assert_no_store(response)


@pytest.mark.integration
def test_real_handler_500_has_no_store(auth_client, monkeypatch):
    def explode(*args, **kwargs):
        raise RuntimeError("simulated failure while creating the session")

    monkeypatch.setattr(auth_service, "_create_session", explode)
    response = auth_client.post(
        REGISTER,
        json={"full_name": "Alex User", "email": f"alex-{uuid.uuid4().hex}@example.com", "password": PASSWORD},
    )
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error."}
    assert "set-cookie" not in response.headers
    assert_no_store(response)