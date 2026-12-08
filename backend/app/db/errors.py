"""Driver-independent PostgreSQL error inspection.

Drivers disagree on exception classes: pg8000 raises IntegrityError only for unique
violations (23505) and ProgrammingError for check (23514) and foreign-key (23503)
violations, whereas psycopg raises IntegrityError for all of them. The SQLSTATE code
is the same everywhere, so application code must decide by SQLSTATE, never by class.

Sources of the SQLSTATE, by driver:
* psycopg 3: orig.sqlstate
* psycopg 2: orig.pgcode
* pg8000:    orig.args[0] is a dict of PostgreSQL error fields, "C" is the SQLSTATE
             and "n" is the constraint name
"""

from typing import Any

# PostgreSQL SQLSTATE codes (https://www.postgresql.org/docs/current/errcodes-appendix.html)
NOT_NULL_VIOLATION = "23502"
FOREIGN_KEY_VIOLATION = "23503"
UNIQUE_VIOLATION = "23505"
CHECK_VIOLATION = "23514"


def _original(error: BaseException) -> Any:
    """The driver exception inside a SQLAlchemy DBAPIError (or the error itself)."""
    return getattr(error, "orig", error)


def _pg8000_fields(orig: Any) -> dict[str, Any]:
    for argument in getattr(orig, "args", ()):
        if isinstance(argument, dict):
            return argument
    return {}


def get_sqlstate(error: BaseException) -> str | None:
    """Return the 5-character SQLSTATE of a database error, or None if it has none."""
    orig = _original(error)
    for attribute in ("sqlstate", "pgcode"):
        value = getattr(orig, attribute, None)
        if value:
            return str(value)
    code = _pg8000_fields(orig).get("C")
    return str(code) if code else None


def get_constraint_name(error: BaseException) -> str | None:
    """Return the violated constraint's name when the driver reports it."""
    orig = _original(error)
    diag = getattr(orig, "diag", None)
    name = getattr(diag, "constraint_name", None)
    if name:
        return str(name)
    name = _pg8000_fields(orig).get("n")
    return str(name) if name else None


def is_unique_violation(error: BaseException, constraint: str | None = None) -> bool:
    """True for a unique violation, optionally only for one named constraint."""
    if get_sqlstate(error) != UNIQUE_VIOLATION:
        return False
    if constraint is None:
        return True
    name = get_constraint_name(error)
    if name is not None:
        return name == constraint
    return constraint in str(error)  # driver did not report the name: fall back to the message