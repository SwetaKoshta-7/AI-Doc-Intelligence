"""Registration, login, session lookup and logout (Modules 2B-2a and 2B-2b).

The functions take `settings` and `now` as parameters instead of reading globals, so
session expiry is testable without sleeping.

Each write function performs ALL of its database changes and then ONE commit:

register_user
    insert user -> flush -> delete the presented old session -> insert new session -> COMMIT
authenticate_user
    (verify password, read-only) -> update user -> purge expired sessions
    -> delete the presented old session -> insert new session -> COMMIT
revoke_session
    delete exactly the presented session -> COMMIT

On any failure the transaction is rolled back, so nothing is half-applied. The caller
sets or clears cookies only after these functions return, i.e. after the commit succeeded.

get_session_user is strictly READ-ONLY: it never writes, never deletes expired rows,
never updates last_seen_at and never extends the absolute session expiry.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import (
    generate_csrf_token,
    generate_session_token,
    hash_password,
    hash_token,
    password_needs_rehash,
    verify_dummy_password,
    verify_password,
)
from app.db.errors import is_unique_violation
from app.models import AuthSession, User

logger = logging.getLogger(__name__)

USERS_EMAIL_UNIQUE_CONSTRAINT = "uq_users_email"
MAX_USER_AGENT_LENGTH = 512
MAX_IP_LENGTH = 45
MAX_COOKIE_TOKEN_LENGTH = 512  # a real token is 43 characters; longer values are garbage


class EmailAlreadyRegisteredError(Exception):
    """An account with this email already exists."""


class InvalidCredentialsError(Exception):
    """Unknown email, wrong password or inactive account (deliberately indistinguishable)."""


@dataclass(frozen=True)
class IssuedSession:
    """What the router needs to build the cookies. `token` is the raw secret."""

    token: str
    csrf_token: str
    expires_at: datetime
    max_age: int


# ---------------------------------------------------------------- helpers


def _email_exists(db: Session, email: str) -> bool:
    return db.scalar(select(User.id).where(User.email == email)) is not None


def _find_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email))


def _clean_text(value: str | None, limit: int) -> str | None:
    if not value:
        return None
    cleaned = value.replace("\x00", "")[:limit]  # PostgreSQL text cannot contain NUL
    return cleaned or None


def _old_token_hash(old_token: str | None) -> str | None:
    if not old_token or len(old_token) > MAX_COOKIE_TOKEN_LENGTH:
        return None
    return hash_token(old_token)


def _revoke_by_hash(db: Session, token_hash: str) -> None:
    """Delete exactly the session identified by this hash (no-op if it is already gone)."""
    db.execute(
        delete(AuthSession)
        .where(AuthSession.token_hash == token_hash)
        .execution_options(synchronize_session=False)
    )


def _create_session(
    db: Session,
    *,
    user_id,
    settings: Settings,
    now: datetime,
    ip_address: str | None,
    user_agent: str | None,
) -> IssuedSession:
    """Stage a new session row (no commit). Only the SHA-256 hash of the token is stored."""
    token = generate_session_token()
    expires_at = now + timedelta(seconds=settings.session_ttl_seconds)  # absolute, never extended
    db.add(
        AuthSession(
            user_id=user_id,
            token_hash=hash_token(token),
            expires_at=expires_at,
            ip_address=_clean_text(ip_address, MAX_IP_LENGTH),
            user_agent=_clean_text(user_agent, MAX_USER_AGENT_LENGTH),
        )
    )
    return IssuedSession(
        token=token,
        csrf_token=generate_csrf_token(token, settings.secret_key),
        expires_at=expires_at,
        max_age=settings.session_ttl_seconds,
    )


# ---------------------------------------------------------------- register


def register_user(
    db: Session,
    *,
    full_name: str,
    email: str,
    password: str,
    settings: Settings,
    now: datetime,
    old_token: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> tuple[User, IssuedSession]:
    """Create the account and its first session in ONE transaction.

    Raises EmailAlreadyRegisteredError for a duplicate email, including the race where
    two registrations pass the pre-check at the same moment (caught by SQLSTATE 23505).
    """
    if _email_exists(db, email):
        raise EmailAlreadyRegisteredError()

    password_hash = hash_password(password)  # CPU-heavy, kept outside the write phase
    old_hash = _old_token_hash(old_token)

    try:
        user = User(full_name=full_name, email=email, password_hash=password_hash)
        db.add(user)
        db.flush()  # a duplicate email surfaces here, before anything else is touched
        if old_hash is not None:
            _revoke_by_hash(db, old_hash)
        issued = _create_session(
            db, user_id=user.id, settings=settings, now=now,
            ip_address=ip_address, user_agent=user_agent,
        )
        db.commit()
    except DBAPIError as exc:
        db.rollback()
        if is_unique_violation(exc, USERS_EMAIL_UNIQUE_CONSTRAINT):
            raise EmailAlreadyRegisteredError() from exc
        raise
    except Exception:
        db.rollback()
        raise

    logger.info("User registered: id=%s", user.id)
    return user, issued


# ---------------------------------------------------------------- login


def authenticate_user(
    db: Session,
    *,
    email: str,
    password: str,
    settings: Settings,
    now: datetime,
    old_token: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> tuple[User, IssuedSession]:
    """Verify credentials and open a fresh session in ONE transaction.

    Unknown email, wrong password and inactive account all raise the same
    InvalidCredentialsError, and all spend one Argon2 verification, so neither the
    response nor its timing reveals which accounts exist or are disabled.
    Failed attempts change nothing in the database (lockout arrives in Module 2C).
    """
    user = _find_user_by_email(db, email)
    if user is None:
        verify_dummy_password(password)
        raise InvalidCredentialsError()

    password_ok = verify_password(password, user.password_hash)
    # The active check comes AFTER the verification so timing does not reveal it.
    if not password_ok or not user.is_active:
        raise InvalidCredentialsError()

    old_hash = _old_token_hash(old_token)
    try:
        if password_needs_rehash(user.password_hash):
            user.password_hash = hash_password(password)
        user.last_login_at = now
        db.execute(
            delete(AuthSession)
            .where(AuthSession.user_id == user.id, AuthSession.expires_at <= now)
            .execution_options(synchronize_session=False)
        )
        if old_hash is not None:
            _revoke_by_hash(db, old_hash)  # a new token is ALWAYS issued: no session fixation
        issued = _create_session(
            db, user_id=user.id, settings=settings, now=now,
            ip_address=ip_address, user_agent=user_agent,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    logger.info("User logged in: id=%s", user.id)
    return user, issued


# ---------------------------------------------------------------- session lookup


def get_session_user(db: Session, token: str | None, now: datetime) -> User | None:
    """Return the user who owns a live session for this raw cookie token, else None.

    "Live" means: a session row with sha256(token) exists, its absolute expiry is still
    in the future (expires_at > now) and the user is active. A deleted user cannot match
    because the foreign key cascades the deletion to their sessions.

    STRICTLY READ-ONLY: no insert, update or delete, no last_seen_at update, no expiry
    extension. Expired rows are left for login to purge. Every failure returns None, so
    the caller cannot (and must not) tell the reasons apart.
    """
    token_hash = _old_token_hash(token)  # None for a missing, empty or over-long cookie
    if token_hash is None:
        return None
    return db.scalar(
        select(User)
        .join(AuthSession, AuthSession.user_id == User.id)
        .where(
            AuthSession.token_hash == token_hash,
            AuthSession.expires_at > now,
            User.is_active.is_(True),
        )
    )


# ---------------------------------------------------------------- logout


def revoke_session(db: Session, token: str | None) -> None:
    """Delete exactly the session named by this raw cookie token, then COMMIT.

    Idempotent: a missing, empty, over-long, unknown or already-revoked token changes
    nothing and raises nothing. Other sessions (of the same or another user) are never
    touched. Nothing is logged from the token. On a database failure the transaction is
    rolled back and the error propagates, so the caller must NOT clear the cookies.
    """
    token_hash = _old_token_hash(token)
    if token_hash is None:
        return  # nothing usable was presented: no database work at all
    try:
        _revoke_by_hash(db, token_hash)
        db.commit()
    except Exception:
        db.rollback()
        raise