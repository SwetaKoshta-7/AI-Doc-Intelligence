"""Tests for app.core.errors: string-only `detail`, no echo of submitted input.

No database needed. The routes below exist only inside these tests.
"""

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.config import Settings, get_settings
from app.core.security import validate_password_policy
from app.main import create_app

ORIGIN = "http://localhost:5173"
GOOD_PASSWORD = "Tr0ub4dor&3-horse"


class RegisterLikeBody(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    password: str

    @field_validator("password")
    @classmethod
    def _password_policy(cls, value: str) -> str:
        problems = validate_password_policy(value)
        if problems:
            raise ValueError(problems[0])  # message is fixed text, never the input
        return value


class StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str


@pytest.fixture
def client():
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, cors_origins=ORIGIN)

    @app.post("/api/_test/register-like")
    def register_like(body: RegisterLikeBody):
        return {"ok": True}

    @app.post("/api/_test/strict")
    def strict(body: StrictBody):
        return {"ok": True}

    @app.get("/api/_test/items/{item_id}")
    def item(item_id: int):
        return {"id": item_id}

    @app.get("/api/_test/teapot")
    def teapot():
        raise HTTPException(status_code=418, detail="I am a teapot", headers={"X-Test": "1"})

    @app.get("/api/_test/rate-limited")
    def rate_limited():
        raise HTTPException(status_code=429, detail="Too many attempts.", headers={"Retry-After": "60"})

    @app.get("/api/_test/dict-detail")
    def dict_detail():
        raise HTTPException(status_code=400, detail={"secret": "LEAK-DICT"})

    @app.get("/api/_test/boom")
    def boom():
        raise RuntimeError("secret internal detail LEAK-500")

    # The Origin header is sent by default because the app requires it on POST.
    with TestClient(app, raise_server_exceptions=False, headers={"Origin": ORIGIN}) as test_client:
        yield test_client


def valid_body(**overrides):
    body = {"full_name": "Alex User", "email": "alex@example.com", "password": GOOD_PASSWORD}
    body.update(overrides)
    return body


# ------------------------------------------------------------------ validation (422)

def test_valid_request_passes(client):
    assert client.post("/api/_test/register-like", json=valid_body()).status_code == 200


def test_short_password_gives_string_detail_and_is_not_echoed(client):
    response = client.post("/api/_test/register-like", json=valid_body(password="LEAK-1"))
    assert response.status_code == 422
    body = response.json()
    assert isinstance(body["detail"], str)
    assert body["detail"] == "Password must contain at least 8 characters."
    assert body["errors"] == [{"field": "password", "message": body["detail"]}]
    assert "LEAK-1" not in response.text


def test_invalid_email_gets_fixed_message_and_is_not_echoed(client):
    response = client.post("/api/_test/register-like", json=valid_body(email="not-an-email"))
    assert response.status_code == 422
    body = response.json()
    assert body["detail"] == "Enter a valid email address."
    assert body["errors"][0]["field"] == "email"
    assert "not-an-email" not in response.text


def test_several_errors_are_listed_and_nothing_is_echoed(client):
    response = client.post(
        "/api/_test/register-like",
        json=valid_body(email="bad-LEAK-email", password="LEAK-2"),
    )
    assert response.status_code == 422
    body = response.json()
    assert isinstance(body["detail"], str)
    assert {error["field"] for error in body["errors"]} == {"email", "password"}
    assert "LEAK" not in response.text


def test_wrong_type_is_reported_without_echo(client):
    response = client.post("/api/_test/register-like", json=valid_body(password=12345678))
    assert response.status_code == 422
    body = response.json()
    assert body["detail"] == "Field 'password' must be text."
    assert "12345678" not in response.text


def test_missing_fields_are_reported_by_name(client):
    response = client.post("/api/_test/register-like", json={})
    assert response.status_code == 422
    body = response.json()
    assert isinstance(body["detail"], str)
    assert {error["field"] for error in body["errors"]} == {"full_name", "email", "password"}
    assert all(error["message"].endswith("is required.") for error in body["errors"])


def test_empty_name_reports_minimum_length(client):
    response = client.post("/api/_test/register-like", json=valid_body(full_name=""))
    assert response.status_code == 422
    assert response.json()["detail"] == "Field 'full_name' must be at least 1 character long."


def test_malformed_json_is_reported_without_echo(client):
    response = client.post(
        "/api/_test/register-like",
        content='{"password": "LEAK-JSON-PW", ',
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422
    body = response.json()
    assert body["detail"] == "Request body is not valid JSON."
    assert body["errors"][0]["field"] == "body"
    assert "LEAK-JSON-PW" not in response.text


def test_non_object_body_is_rejected_with_string_detail(client):
    response = client.post("/api/_test/register-like", json=[])
    assert response.status_code == 422
    body = response.json()
    assert isinstance(body["detail"], str)
    assert body["errors"][0]["field"] == "body"


def test_unexpected_field_name_and_value_are_not_echoed(client):
    response = client.post("/api/_test/strict", json={"name": "x", "LEAK-KEY": "LEAK-VAL"})
    assert response.status_code == 422
    body = response.json()
    assert body["detail"] == "Request contains an unexpected field."
    assert "LEAK" not in response.text


def test_invalid_path_parameter_is_not_echoed(client):
    response = client.get("/api/_test/items/abc-LEAK")
    assert response.status_code == 422
    body = response.json()
    assert body["detail"] == "Field 'item_id' must be a whole number."
    assert "abc-LEAK" not in response.text


def test_validation_response_never_contains_input_or_ctx_keys(client):
    response = client.post("/api/_test/register-like", json=valid_body(password="LEAK-3"))
    assert "input" not in response.text
    assert "ctx" not in response.text


# ------------------------------------------------------------------ HTTP errors

def test_unknown_route_returns_404_with_string_detail(client):
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}


def test_wrong_method_returns_405_with_allow_header(client):
    response = client.get("/api/_test/register-like")
    assert response.status_code == 405
    assert response.json() == {"detail": "Method Not Allowed"}
    assert "POST" in response.headers["allow"]


def test_http_exception_keeps_status_message_and_headers(client):
    response = client.get("/api/_test/teapot")
    assert response.status_code == 418
    assert response.json() == {"detail": "I am a teapot"}
    assert response.headers["x-test"] == "1"


def test_retry_after_header_is_preserved(client):
    response = client.get("/api/_test/rate-limited")
    assert response.status_code == 429
    assert response.json() == {"detail": "Too many attempts."}
    assert response.headers["retry-after"] == "60"


def test_non_string_detail_is_replaced_by_status_phrase(client):
    response = client.get("/api/_test/dict-detail")
    assert response.status_code == 400
    assert response.json() == {"detail": "Bad Request"}
    assert "LEAK-DICT" not in response.text


# ------------------------------------------------------------------ unexpected errors

def test_unexpected_exception_returns_generic_500_without_details(client):
    response = client.get("/api/_test/boom")
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error."}
    assert "LEAK-500" not in response.text
    assert "RuntimeError" not in response.text