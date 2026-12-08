"""Health endpoint tests. These do not need a running database."""

from sqlalchemy.exc import OperationalError

from app import __version__
from app.db.session import get_db


class _BrokenSession:
    """Simulates PostgreSQL being down: every query raises a real SQLAlchemy error."""

    def execute(self, *args, **kwargs):
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))


def test_liveness_returns_ok_without_database(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["version"] == __version__


def test_readiness_returns_503_when_database_is_down(client):
    client.app.dependency_overrides[get_db] = lambda: _BrokenSession()
    response = client.get("/api/health/ready")
    assert response.status_code == 503
    assert response.json() == {
        "status": "unavailable",
        "database": False,
        "pgvector": False,
        "pgvector_version": None,
    }


def test_cors_allows_configured_origin_with_credentials(client):
    response = client.get("/api/health", headers={"Origin": "http://localhost:5173"})
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert response.headers["access-control-allow-credentials"] == "true"


def test_cors_does_not_allow_unknown_origin(client):
    response = client.get("/api/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in response.headers