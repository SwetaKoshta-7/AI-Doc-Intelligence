"""Tests for app.db.errors.

The first group builds real pg8000 exception objects (no database needed) plus
psycopg-style fakes. The `integration` group triggers genuine constraint violations
in your PostgreSQL inside a transaction that is always rolled back; it is SKIPPED if
PostgreSQL is unreachable.
"""

import types
import uuid

import pg8000
import pytest
from sqlalchemy.exc import DBAPIError

from app.db.errors import (
    CHECK_VIOLATION,
    FOREIGN_KEY_VIOLATION,
    UNIQUE_VIOLATION,
    get_constraint_name,
    get_sqlstate,
    is_unique_violation,
)
from app.db.session import get_engine, get_session_factory
from app.models import User


def _fields(code: str, constraint: str | None = None) -> dict:
    fields = {"S": "ERROR", "V": "ERROR", "C": code, "M": f"violation {constraint or ''}"}
    if constraint:
        fields["n"] = constraint
    return fields


def _wrap(orig: BaseException) -> DBAPIError:
    return DBAPIError("INSERT ...", {}, orig)


# ------------------------------------------------------------------ pg8000

def test_sqlstate_from_pg8000_programming_error_check_violation():
    error = _wrap(pg8000.ProgrammingError(_fields(CHECK_VIOLATION, "ck_users_email_lowercase")))
    assert get_sqlstate(error) == CHECK_VIOLATION
    assert get_constraint_name(error) == "ck_users_email_lowercase"


def test_sqlstate_from_pg8000_programming_error_foreign_key_violation():
    error = _wrap(pg8000.ProgrammingError(_fields(FOREIGN_KEY_VIOLATION, "fk_x")))
    assert get_sqlstate(error) == FOREIGN_KEY_VIOLATION


def test_sqlstate_from_pg8000_integrity_error_unique_violation():
    error = _wrap(pg8000.IntegrityError(_fields(UNIQUE_VIOLATION, "uq_users_email")))
    assert get_sqlstate(error) == UNIQUE_VIOLATION


def test_is_unique_violation_without_constraint_filter():
    error = _wrap(pg8000.IntegrityError(_fields(UNIQUE_VIOLATION, "uq_users_email")))
    assert is_unique_violation(error) is True


def test_is_unique_violation_matches_only_the_named_constraint():
    error = _wrap(pg8000.IntegrityError(_fields(UNIQUE_VIOLATION, "uq_users_email")))
    assert is_unique_violation(error, "uq_users_email") is True
    assert is_unique_violation(error, "uq_auth_sessions_token_hash") is False


def test_check_violation_is_not_a_unique_violation():
    error = _wrap(pg8000.ProgrammingError(_fields(CHECK_VIOLATION, "ck_users_email_lowercase")))
    assert is_unique_violation(error) is False


def test_pg8000_error_without_fields_has_no_sqlstate():
    error = _wrap(pg8000.InterfaceError("could not connect"))
    assert get_sqlstate(error) is None
    assert get_constraint_name(error) is None
    assert is_unique_violation(error) is False


def test_unique_violation_without_reported_constraint_falls_back_to_message():
    fields = {"S": "ERROR", "C": UNIQUE_VIOLATION, "M": 'duplicate key value violates unique constraint "uq_users_email"'}
    error = _wrap(pg8000.IntegrityError(fields))
    assert is_unique_violation(error, "uq_users_email") is True
    assert is_unique_violation(error, "uq_other") is False


# ------------------------------------------------------------------ other drivers (fakes)

def test_psycopg3_style_error():
    class FakePsycopg3Error(Exception):
        sqlstate = UNIQUE_VIOLATION
        diag = types.SimpleNamespace(constraint_name="uq_users_email")

    error = _wrap(FakePsycopg3Error("duplicate"))
    assert get_sqlstate(error) == UNIQUE_VIOLATION
    assert get_constraint_name(error) == "uq_users_email"
    assert is_unique_violation(error, "uq_users_email") is True


def test_psycopg2_style_error():
    class FakePsycopg2Error(Exception):
        pgcode = CHECK_VIOLATION

    assert get_sqlstate(_wrap(FakePsycopg2Error("check"))) == CHECK_VIOLATION


def test_unwrapped_driver_error_is_accepted():
    assert get_sqlstate(pg8000.ProgrammingError(_fields(CHECK_VIOLATION))) == CHECK_VIOLATION


def test_unrelated_exception_has_no_sqlstate():
    assert get_sqlstate(ValueError("nope")) is None
    assert is_unique_violation(ValueError("nope")) is False


# ------------------------------------------------------------------ real database

@pytest.fixture
def session():
    try:
        with get_engine().connect():
            pass
    except (DBAPIError, OSError):
        pytest.skip("PostgreSQL not reachable. Run: docker compose up -d postgres")
    db = get_session_factory()()
    try:
        yield db
    finally:
        db.rollback()  # nothing here is ever committed
        db.close()


def _user(email: str) -> User:
    return User(full_name="Errors Test", email=email, password_hash="not-a-real-hash")


@pytest.mark.integration
def test_real_unique_violation_is_detected(session):
    email = f"dup-{uuid.uuid4().hex}@example.com"
    session.add(_user(email))
    session.flush()
    with pytest.raises(DBAPIError) as excinfo:
        with session.begin_nested():
            session.add(_user(email))
            session.flush()
    assert get_sqlstate(excinfo.value) == UNIQUE_VIOLATION
    assert is_unique_violation(excinfo.value, "uq_users_email") is True
    assert is_unique_violation(excinfo.value, "uq_something_else") is False


@pytest.mark.integration
def test_real_check_violation_is_detected(session):
    with pytest.raises(DBAPIError) as excinfo:
        with session.begin_nested():
            session.add(_user(f"UPPER-{uuid.uuid4().hex}@example.com"))
            session.flush()
    assert get_sqlstate(excinfo.value) == CHECK_VIOLATION
    assert get_constraint_name(excinfo.value) == "ck_users_email_lowercase"
    assert is_unique_violation(excinfo.value) is False