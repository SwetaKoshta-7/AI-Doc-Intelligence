"""Database engine and session management.

The engine and session factory are created lazily (on first use) and cached, so
importing this module never opens a connection. `get_db` is the FastAPI dependency;
Celery tasks (Stage 5) will use `get_session_factory()` directly.
"""

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    return create_engine(
        settings.database_url,
        echo=settings.db_echo,
        pool_pre_ping=True,  # drop dead connections (e.g. after Postgres restarts)
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
    )


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, always closed afterwards."""
    db = get_session_factory()()
    try:
        yield db
    finally:
        db.close()


def dispose_engine() -> None:
    """Close pooled connections (called on application shutdown)."""
    get_engine().dispose()
    get_session_factory.cache_clear()
    get_engine.cache_clear()