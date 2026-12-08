"""Application settings, loaded from environment variables and the optional backend/.env file.

All configuration goes through the `Settings` class so values are typed and validated
once at startup. Secrets (database passwords, SECRET_KEY) are never hardcoded for
production: a production run refuses to start with the development defaults.

Database driver: pg8000 (pure Python). It needs no native DLLs or libpq, which makes
it work on locked-down Windows machines.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# SQLAlchemy dialect+driver prefix used everywhere in this project.
DB_URL_PREFIX = "postgresql+pg8000://"

# Matches the defaults in docker-compose.yml. For LOCAL DEVELOPMENT ONLY.
DEFAULT_DEV_DATABASE_URL = (
    "postgresql+pg8000://documind:documind_dev_password@localhost:5432/documind"
)

# Used when SECRET_KEY is not set. For LOCAL DEVELOPMENT ONLY; production rejects it.
DEFAULT_DEV_SECRET_KEY = "dev-only-insecure-secret-key-change-me-before-deploying"
MIN_PRODUCTION_SECRET_LENGTH = 32

# URL prefixes that are accepted and rewritten to the pg8000 dialect.
# "postgresql+psycopg://" is included so an old .env keeps working.
_REWRITABLE_PREFIXES = (
    "postgresql+psycopg://",
    "postgresql://",
    "postgres://",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",  # .env also holds docker-compose variables (POSTGRES_*)
    )

    # Application
    app_name: str = "DocuMind AI Backend"
    environment: Literal["development", "testing", "production"] = "development"
    debug: bool = False
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    # Database
    database_url: str = DEFAULT_DEV_DATABASE_URL
    db_echo: bool = False
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=10, ge=0, le=100)

    # CORS: comma-separated exact origins (kept as a string so .env parsing is simple)
    cors_origins: str = "http://localhost:5173"

    # Security / sessions
    secret_key: str = DEFAULT_DEV_SECRET_KEY
    session_ttl_hours: int = Field(default=168, ge=1, le=24 * 90)
    session_cookie_name: str = Field(default="documind_session", min_length=1, max_length=64)
    csrf_cookie_name: str = Field(default="csrf_token", min_length=1, max_length=64)
    # None = follow the environment (secure only in production).
    cookie_secure: bool | None = None
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    csrf_enforce_token: bool = False
    login_max_attempts: int = Field(default=5, ge=1, le=100)
    login_lock_minutes: int = Field(default=15, ge=1, le=1440)

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_log_level(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value

    @field_validator("cookie_samesite", mode="before")
    @classmethod
    def _lower_samesite(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("cookie_secure", mode="before")
    @classmethod
    def _empty_cookie_secure_is_none(cls, value: object) -> object:
        # "COOKIE_SECURE=" in .env arrives as an empty string: treat it as "not set".
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("database_url")
    @classmethod
    def _normalise_database_url(cls, value: str) -> str:
        value = value.strip()
        for prefix in _REWRITABLE_PREFIXES:
            if value.startswith(prefix):
                value = DB_URL_PREFIX + value[len(prefix):]
                break
        if not value.startswith(DB_URL_PREFIX):
            raise ValueError(
                "DATABASE_URL must be a PostgreSQL URL, e.g. "
                "postgresql+pg8000://user:password@localhost:5432/dbname"
            )
        return value

    @field_validator("cors_origins")
    @classmethod
    def _validate_cors_origins(cls, value: str) -> str:
        origins = [o.strip().rstrip("/") for o in value.split(",") if o.strip()]
        if not origins:
            raise ValueError("CORS_ORIGINS must contain at least one origin")
        for origin in origins:
            if origin == "*":
                raise ValueError(
                    "CORS_ORIGINS cannot be '*' because cookie-based auth requires exact origins"
                )
            if not origin.startswith(("http://", "https://")):
                raise ValueError(f"Invalid CORS origin '{origin}': must start with http:// or https://")
        return ",".join(origins)

    @model_validator(mode="after")
    def _validate_security(self) -> "Settings":
        if self.cookie_samesite == "none" and not self.use_secure_cookies:
            raise ValueError("COOKIE_SAMESITE=none requires secure cookies (COOKIE_SECURE=true)")
        if self.environment == "production":
            if self.database_url == DEFAULT_DEV_DATABASE_URL:
                raise ValueError("Refusing to run in production with the default development DATABASE_URL")
            if self.secret_key == DEFAULT_DEV_SECRET_KEY:
                raise ValueError("Refusing to run in production with the default development SECRET_KEY")
            if len(self.secret_key) < MIN_PRODUCTION_SECRET_LENGTH:
                raise ValueError(
                    f"SECRET_KEY must be at least {MIN_PRODUCTION_SECRET_LENGTH} characters in production"
                )
            if self.cookie_secure is False:
                raise ValueError("COOKIE_SECURE cannot be false in production")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return self.cors_origins.split(",")

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def use_secure_cookies(self) -> bool:
        """Whether cookies get the Secure flag: explicit setting, else production only."""
        return self.is_production if self.cookie_secure is None else self.cookie_secure

    @property
    def session_ttl_seconds(self) -> int:
        return self.session_ttl_hours * 3600


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings object (created once)."""
    return Settings()