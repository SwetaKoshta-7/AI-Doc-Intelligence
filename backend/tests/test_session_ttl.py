"""The session lifetime derives from SESSION_TTL_HOURS (default: 168 hours = 7 days)."""

import pytest

from app.core.config import Settings

SEVEN_DAYS_IN_SECONDS = 7 * 24 * 3600  # 604800


def test_default_is_seven_days():
    settings = Settings(_env_file=None)
    assert settings.session_ttl_hours == 168
    assert settings.session_ttl_seconds == SEVEN_DAYS_IN_SECONDS == 604800


def test_value_is_read_from_the_environment_variable(monkeypatch):
    monkeypatch.setenv("SESSION_TTL_HOURS", "168")
    settings = Settings(_env_file=None)
    assert settings.session_ttl_hours == 168
    assert settings.session_ttl_seconds == 604800


@pytest.mark.parametrize("hours,seconds", [(1, 3600), (24, 86400), (720, 2_592_000)])
def test_seconds_are_hours_times_3600(monkeypatch, hours, seconds):
    monkeypatch.setenv("SESSION_TTL_HOURS", str(hours))
    assert Settings(_env_file=None).session_ttl_seconds == seconds