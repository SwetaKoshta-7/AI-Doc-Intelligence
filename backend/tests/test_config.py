"""Unit tests for settings validation (no database needed)."""

import pytest
from pydantic import ValidationError

from app.core.config import DEFAULT_DEV_DATABASE_URL, DEFAULT_DEV_SECRET_KEY, Settings

PROD_DB = "postgresql+pg8000://app:s3cret@db.internal:5432/documind"
PROD_KEY = "x" * 48


def make(**overrides) -> Settings:
    # _env_file=None so a developer's real .env cannot influence these tests.
    return Settings(_env_file=None, **overrides)


def make_prod(**overrides) -> Settings:
    values = {"environment": "production", "database_url": PROD_DB, "secret_key": PROD_KEY}
    values.update(overrides)
    return make(**values)


# ---- database / CORS (unchanged behaviour from Stage 1) ----

def test_defaults_are_valid():
    settings = make(database_url=DEFAULT_DEV_DATABASE_URL)
    assert settings.environment == "development"
    assert settings.cors_origin_list == ["http://localhost:5173"]


def test_default_database_url_uses_pg8000():
    assert DEFAULT_DEV_DATABASE_URL.startswith("postgresql+pg8000://")


def test_cors_origins_are_split_and_trailing_slash_removed():
    settings = make(cors_origins="http://localhost:5173/, http://127.0.0.1:5173")
    assert settings.cors_origin_list == ["http://localhost:5173", "http://127.0.0.1:5173"]


def test_cors_wildcard_is_rejected():
    with pytest.raises(ValidationError):
        make(cors_origins="*")


def test_cors_origin_without_scheme_is_rejected():
    with pytest.raises(ValidationError):
        make(cors_origins="localhost:5173")


def test_plain_postgresql_url_is_normalised_to_pg8000():
    settings = make(database_url="postgresql://u:p@localhost:5432/db")
    assert settings.database_url == "postgresql+pg8000://u:p@localhost:5432/db"


def test_postgres_scheme_is_normalised_to_pg8000():
    settings = make(database_url="postgres://u:p@localhost:5432/db")
    assert settings.database_url == "postgresql+pg8000://u:p@localhost:5432/db"


def test_legacy_psycopg_url_is_rewritten_to_pg8000():
    settings = make(database_url="postgresql+psycopg://u:p@localhost:5432/db")
    assert settings.database_url == "postgresql+pg8000://u:p@localhost:5432/db"


def test_pg8000_url_is_kept_as_is():
    url = "postgresql+pg8000://u:p@localhost:5432/db"
    assert make(database_url=url).database_url == url


def test_non_postgres_url_is_rejected():
    with pytest.raises(ValidationError):
        make(database_url="sqlite:///test.db")


def test_log_level_is_case_insensitive():
    assert make(log_level="debug").log_level == "DEBUG"


# ---- production protection ----

def test_production_rejects_default_database_url():
    with pytest.raises(ValidationError):
        make(environment="production", database_url=DEFAULT_DEV_DATABASE_URL, secret_key=PROD_KEY)


def test_production_rejects_default_secret_key():
    with pytest.raises(ValidationError):
        make(environment="production", database_url=PROD_DB, secret_key=DEFAULT_DEV_SECRET_KEY)


def test_production_rejects_short_secret_key():
    with pytest.raises(ValidationError):
        make_prod(secret_key="short")


def test_production_rejects_insecure_cookies():
    with pytest.raises(ValidationError):
        make_prod(cookie_secure=False)


def test_production_accepts_valid_configuration():
    settings = make_prod()
    assert settings.is_production
    assert settings.use_secure_cookies is True


# ---- security / session settings ----

def test_session_defaults():
    settings = make()
    assert settings.session_ttl_hours == 168
    assert settings.session_ttl_seconds == 168 * 3600
    assert settings.session_cookie_name == "documind_session"
    assert settings.cookie_samesite == "lax"
    assert settings.csrf_enforce_token is False
    assert settings.login_max_attempts == 5
    assert settings.login_lock_minutes == 15


def test_secure_cookies_follow_environment_by_default():
    assert make().use_secure_cookies is False
    assert make_prod().use_secure_cookies is True


def test_secure_cookies_can_be_overridden_in_development():
    assert make(cookie_secure=True).use_secure_cookies is True


def test_empty_cookie_secure_means_not_set():
    assert make(cookie_secure="").cookie_secure is None


def test_samesite_is_case_insensitive():
    assert make(cookie_samesite="STRICT").cookie_samesite == "strict"


def test_samesite_none_requires_secure_cookies():
    with pytest.raises(ValidationError):
        make(cookie_samesite="none")
    assert make(cookie_samesite="none", cookie_secure=True).cookie_samesite == "none"


def test_invalid_samesite_is_rejected():
    with pytest.raises(ValidationError):
        make(cookie_samesite="sometimes")


@pytest.mark.parametrize("field,value", [
    ("session_ttl_hours", 0),
    ("login_max_attempts", 0),
    ("login_lock_minutes", 0),
])
def test_out_of_range_security_numbers_are_rejected(field, value):
    with pytest.raises(ValidationError):
        make(**{field: value})