"""Health endpoints.

GET /api/health        liveness: the process is up (does not touch the database).
GET /api/health/ready  readiness: PostgreSQL is reachable AND the pgvector extension
                       is installed. Returns HTTP 503 otherwise.
"""

import logging

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import __version__
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.schemas.health import LivenessResponse, ReadinessResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/health", tags=["health"])


@router.get("", response_model=LivenessResponse)
def liveness(settings: Settings = Depends(get_settings)) -> LivenessResponse:
    return LivenessResponse(
        status="ok",
        app=settings.app_name,
        environment=settings.environment,
        version=__version__,
    )


@router.get("/ready", response_model=ReadinessResponse)
def readiness(response: Response, db: Session = Depends(get_db)) -> ReadinessResponse:
    try:
        db.execute(text("SELECT 1"))
        pgvector_version = db.execute(
            text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        ).scalar_one_or_none()
    except SQLAlchemyError:
        logger.exception("Readiness check failed: database unreachable")
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return ReadinessResponse(status="unavailable", database=False, pgvector=False)

    if pgvector_version is None:
        logger.error("Readiness check failed: pgvector extension is not installed (run 'alembic upgrade head')")
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return ReadinessResponse(status="unavailable", database=True, pgvector=False)

    return ReadinessResponse(
        status="ok", database=True, pgvector=True, pgvector_version=pgvector_version
    )