"""FastAPI application factory.

Run from the backend/ folder:
    uvicorn app.main:app --reload --port 8000
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.routers import auth, health
from app.core.cache_control import NoStoreMiddleware
from app.core.config import get_settings
from app.core.csrf import verify_origin
from app.core.errors import register_exception_handlers
from app.core.logging import setup_logging
from app.db.session import dispose_engine

API_PREFIX = "/api"
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    setup_logging("DEBUG" if settings.debug else settings.log_level)
    logger.info("Starting %s (%s) v%s", settings.app_name, settings.environment, __version__)
    yield
    dispose_engine()
    logger.info("Shutdown complete")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        debug=settings.debug,
        lifespan=lifespan,
        # Origin/Referer check for every state-changing request (POST, PUT, PATCH, DELETE).
        dependencies=[Depends(verify_origin)],
        # Interactive docs are useful in development but hidden in production.
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None,
        openapi_url=None if settings.is_production else "/openapi.json",
    )

    # Every error leaves the API as {"detail": "<string>"}.
    register_exception_handlers(app)

    # Cookie auth: exact origins + credentials. X-CSRF-Token is allowed now so the
    # CSRF token check added in Module 2C needs no CORS change.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-CSRF-Token"],
    )

    # Added AFTER CORS, so it is the outermost user middleware: "Cache-Control: no-store"
    # is set on every /api/auth/* response (the 500 case is handled in app/core/errors.py).
    app.add_middleware(NoStoreMiddleware)

    app.include_router(health.router, prefix=API_PREFIX)
    app.include_router(auth.router, prefix=API_PREFIX)
    return app


app = create_app()