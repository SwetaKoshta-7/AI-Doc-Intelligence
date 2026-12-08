"""Integration tests against the real PostgreSQL started by docker compose.

If the database is not reachable these tests are SKIPPED (not failed), with a
reason telling you what to start. Run 'alembic upgrade head' first, otherwise the
pgvector assertions fail on purpose.
"""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db.session import get_engine, get_session_factory

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def db_session():
    # pg8000 reports an unreachable server as InterfaceError (not OperationalError),
    # so catch their common parent, DBAPIError. OSError covers raw socket failures.
    try:
        with get_engine().connect():
            pass
    except (DBAPIError, OSError):
        pytest.skip("PostgreSQL not reachable. Run: docker compose up -d postgres")
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


def test_database_answers_select_one(db_session):
    assert db_session.execute(text("SELECT 1")).scalar_one() == 1


def test_pgvector_extension_is_installed(db_session):
    version = db_session.execute(
        text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
    ).scalar_one_or_none()
    assert version is not None, "pgvector missing. Run: alembic upgrade head"


def test_readiness_endpoint_reports_ok(client, db_session):
    response = client.get("/api/health/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] is True
    assert body["pgvector"] is True