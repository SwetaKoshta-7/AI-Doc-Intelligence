"""Tests for the Origin / Referer check (app.core.csrf). No database needed."""

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.csrf import (
    MSG_MISSING,
    MSG_NOT_ALLOWED,
    check_request_origin,
    normalize_origin,
)
from app.main import create_app

LOCAL = "http://localhost:5173"
PROD = "https://app.example.com"
ALLOWED = frozenset({("http", "localhost", 5173), ("https", "app.example.com", 443)})

UNSAFE_METHODS = ["POST", "PUT", "PATCH", "DELETE"]
SAFE_METHODS = ["GET", "HEAD", "OPTIONS"]


# ------------------------------------------------------------------ normalize_origin

@pytest.mark.parametrize("value,expected", [
    ("http://localhost:5173", ("http", "localhost", 5173)),
    ("HTTP://LocalHost:5173", ("http", "localhost", 5173)),
    ("https://app.example.com", ("https", "app.example.com", 443)),
    ("https://app.example.com:443", ("https", "app.example.com", 443)),
    ("http://example.com", ("http", "example.com", 80)),
    ("http://127.0.0.1:5173", ("http", "127.0.0.1", 5173)),
])
def test_valid_origins_are_normalised(value, expected):
    assert normalize_origin(value) == expected


@pytest.mark.parametrize("value", [
    None,
    "",
    "   ",
    "null",
    "NULL",
    "localhost:5173",                    # no scheme
    "ftp://localhost:5173",              # not http(s)
    "http://",                           # no host
    "http://localhost:abc",              # bad port
    "http://localhost:99999",            # port out of range
    "http://localhost:5173.evil.com",    # host/port confusion
    "http://user@localhost:5173",        # credentials in the URL
    "http://localhost:5173@evil.com",    # real host is evil.com, and it has credentials
    "http://localhost:5173/path",        # an Origin never has a path
    "http://localhost:5173?x=1",
    "http://localhost:5173#frag",
    "http://" + "a" * 3000,              # absurdly long
])
def test_invalid_origins_are_rejected_by_normalisation(value):
    assert normalize_origin(value) is None


def test_full_urls_are_accepted_only_with_allow_path():
    url = "http://localhost:5173/a/b?x=1#f"
    assert normalize_origin(url) is None
    assert normalize_origin(url, allow_path=True) == ("http", "localhost", 5173)


# ------------------------------------------------------------------ check_request_origin

@pytest.mark.parametrize("origin", [LOCAL, "HTTP://LOCALHOST:5173", PROD, "https://app.example.com:443"])
def test_allowed_origin_is_accepted(origin):
    assert check_request_origin(origin, None, ALLOWED) is None


@pytest.mark.parametrize("origin", [
    "http://evil.example",
    "https://localhost:5173",            # scheme differs
    "http://localhost:5174",             # port differs
    "http://localhost",                  # port differs (80 vs 5173)
    "http://127.0.0.1:5173",             # host differs
    "http://app.example.com",            # scheme differs (http vs https)
    "https://app.example.com:8443",      # port differs
    "http://localhost:5173.evil.com",
    "http://localhost.evil.com:5173",
    "null",
    "",
])
def test_foreign_or_invalid_origin_is_rejected(origin):
    assert check_request_origin(origin, None, ALLOWED) == MSG_NOT_ALLOWED


def test_origin_wins_over_referer_in_both_directions():
    assert check_request_origin(LOCAL, "http://evil.example/page", ALLOWED) is None
    assert check_request_origin("http://evil.example", LOCAL + "/page", ALLOWED) == MSG_NOT_ALLOWED


def test_null_origin_is_not_rescued_by_a_valid_referer():
    assert check_request_origin("null", LOCAL + "/page", ALLOWED) == MSG_NOT_ALLOWED


def test_referer_is_used_when_origin_is_absent():
    assert check_request_origin(None, LOCAL + "/some/page?x=1", ALLOWED) is None
    assert check_request_origin(None, PROD + "/login", ALLOWED) is None


@pytest.mark.parametrize("referer", [
    "http://evil.example/page",
    "http://evil.example/http://localhost:5173/",   # allowed origin hidden in the path
    "not a url",
    "",
])
def test_bad_referer_is_rejected_when_origin_is_absent(referer):
    assert check_request_origin(None, referer, ALLOWED) == MSG_NOT_ALLOWED


def test_missing_origin_and_referer_is_rejected():
    assert check_request_origin(None, None, ALLOWED) == MSG_MISSING


# ------------------------------------------------------------------ through the application

@pytest.fixture
def calls():
    return []


@pytest.fixture
def client(calls):
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, cors_origins=f"{LOCAL},{PROD}"
    )

    @app.api_route("/api/_test/mutate", methods=SAFE_METHODS + UNSAFE_METHODS)
    def mutate():
        calls.append(1)
        return {"ok": True}

    with TestClient(app) as test_client:
        yield test_client


@pytest.mark.parametrize("method", UNSAFE_METHODS)
@pytest.mark.parametrize("origin", [LOCAL, "HTTP://LOCALHOST:5173", PROD, "https://app.example.com:443"])
def test_unsafe_method_with_allowed_origin_is_accepted(client, calls, method, origin):
    response = client.request(method, "/api/_test/mutate", headers={"Origin": origin})
    assert response.status_code == 200
    assert calls == [1]


@pytest.mark.parametrize("method", UNSAFE_METHODS)
def test_unsafe_method_with_foreign_origin_is_rejected(client, calls, method):
    response = client.request(method, "/api/_test/mutate", headers={"Origin": "http://evil.example"})
    assert response.status_code == 403
    assert response.json() == {"detail": MSG_NOT_ALLOWED}
    assert calls == []  # the handler never ran


@pytest.mark.parametrize("method", UNSAFE_METHODS)
def test_unsafe_method_with_null_origin_is_rejected(client, calls, method):
    response = client.request(method, "/api/_test/mutate", headers={"Origin": "null"})
    assert response.status_code == 403
    assert response.json() == {"detail": MSG_NOT_ALLOWED}
    assert calls == []


@pytest.mark.parametrize("method", UNSAFE_METHODS)
def test_unsafe_method_without_origin_or_referer_is_rejected(client, calls, method):
    response = client.request(method, "/api/_test/mutate")
    assert response.status_code == 403
    assert response.json() == {"detail": MSG_MISSING}
    assert calls == []


@pytest.mark.parametrize("origin", [
    "https://localhost:5173",
    "http://localhost:5174",
    "http://localhost",
    "http://127.0.0.1:5173",
    "http://app.example.com",
    "https://app.example.com:8443",
    "http://localhost:5173.evil.com",
])
def test_scheme_host_or_port_mismatch_is_rejected(client, calls, origin):
    response = client.post("/api/_test/mutate", headers={"Origin": origin})
    assert response.status_code == 403
    assert calls == []


def test_referer_fallback_works_only_without_origin(client, calls):
    allowed = client.post("/api/_test/mutate", headers={"Referer": LOCAL + "/login?next=/docs"})
    assert allowed.status_code == 200

    foreign = client.post("/api/_test/mutate", headers={"Referer": "http://evil.example/login"})
    assert foreign.status_code == 403

    # A bad Origin is not rescued by a good Referer.
    mixed = client.post(
        "/api/_test/mutate",
        headers={"Origin": "http://evil.example", "Referer": LOCAL + "/login"},
    )
    assert mixed.status_code == 403
    assert calls == [1]  # only the first request reached the handler


@pytest.mark.parametrize("method", SAFE_METHODS)
def test_safe_methods_are_never_blocked_by_the_origin_check(client, method):
    assert client.request(method, "/api/_test/mutate").status_code == 200
    foreign = client.request(method, "/api/_test/mutate", headers={"Origin": "http://evil.example"})
    assert foreign.status_code == 200


def test_cors_preflight_is_not_blocked(client):
    response = client.options(
        "/api/_test/mutate",
        headers={
            "Origin": LOCAL,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == LOCAL


def test_rejection_body_has_string_detail_and_sets_no_cookie(client):
    response = client.post("/api/_test/mutate", headers={"Origin": "http://evil.example"})
    assert isinstance(response.json()["detail"], str)
    assert "set-cookie" not in response.headers