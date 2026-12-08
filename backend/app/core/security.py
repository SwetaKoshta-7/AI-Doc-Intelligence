"""Security primitives for authentication.

Pure functions with no database or web-framework dependency, so they are easy to
test and to explain:

* Password hashing with Argon2id (argon2-cffi), including a constant-work dummy
  verification used to hide whether an email address is registered.
* Password policy checks.
* Opaque session tokens. The browser holds the raw token; the database stores only
  its SHA-256 hash, so a leaked database cannot be replayed as live sessions.
* CSRF tokens bound to a session (HMAC of the session token).
"""

import hashlib
import hmac
import secrets
from functools import lru_cache

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128  # upper bound prevents hashing-based denial of service

# argon2-cffi defaults follow RFC 9106 (low-memory profile) and produce "$argon2id$..."
# hashes. Parameters are stored inside each hash, so they can be raised later
# without invalidating existing users.
_hasher = PasswordHasher()

_COMMON_PASSWORDS = frozenset(
    {
        "password", "password1", "password12", "password123", "passw0rd", "p@ssw0rd",
        "12345678", "123456789", "1234567890", "11111111", "00000000", "87654321",
        "qwerty123", "qwertyui", "qwertyuiop", "1q2w3e4r", "1qaz2wsx", "abc12345",
        "iloveyou", "admin123", "administrator", "letmein1", "welcome1", "welcome123",
        "monkey123", "dragon123", "football1", "baseball1", "sunshine1", "princess1",
        "changeme", "changeme123", "trustno1", "whatever1",
    }
)


# ---------------------------------------------------------------- email


def normalize_email(email: str) -> str:
    """Emails are stored and compared lowercase and trimmed."""
    return email.strip().lower()


# ---------------------------------------------------------------- passwords


def hash_password(password: str) -> str:
    """Return a self-describing Argon2id hash (random salt each call)."""
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """True only if the password matches. Malformed hashes return False, never raise."""
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    """True if the stored hash uses weaker parameters than the current configuration."""
    try:
        return _hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


@lru_cache
def _dummy_hash() -> str:
    return _hasher.hash("documind-dummy-password-for-timing-equalisation")


def verify_dummy_password(password: str) -> None:
    """Spend the same effort as a real verification.

    Called when the email does not exist, so response time does not reveal which
    accounts are registered.
    """
    verify_password(password, _dummy_hash())


def validate_password_policy(password: str, *, email: str | None = None) -> list[str]:
    """Return a list of human-readable problems (empty list means the password is acceptable)."""
    problems: list[str] = []
    if len(password) < PASSWORD_MIN_LENGTH:
        problems.append(f"Password must contain at least {PASSWORD_MIN_LENGTH} characters.")
    if len(password) > PASSWORD_MAX_LENGTH:
        problems.append(f"Password must not be longer than {PASSWORD_MAX_LENGTH} characters.")
    if password and not password.strip():
        problems.append("Password cannot consist only of spaces.")
    if password.lower() in _COMMON_PASSWORDS:
        problems.append("This password is too common. Choose a less predictable one.")
    if email:
        normalized = normalize_email(email)
        local_part = normalized.split("@", 1)[0]
        if password.lower() in {normalized, local_part}:
            problems.append("Password must not be the same as your email address.")
    return problems


# ---------------------------------------------------------------- session tokens


def generate_session_token() -> str:
    """A 256-bit random, URL-safe token. This is the value placed in the cookie."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """SHA-256 hex digest (64 chars). Safe for high-entropy random tokens."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- CSRF


def generate_csrf_token(session_token: str, secret_key: str) -> str:
    """Signed double-submit token: HMAC-SHA256(secret_key, session_token).

    Bound to one session and needs no server-side storage.
    """
    return hmac.new(
        secret_key.encode("utf-8"), session_token.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def verify_csrf_token(candidate: str | None, session_token: str, secret_key: str) -> bool:
    if not candidate:
        return False
    expected = generate_csrf_token(session_token, secret_key)
    return hmac.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8"))