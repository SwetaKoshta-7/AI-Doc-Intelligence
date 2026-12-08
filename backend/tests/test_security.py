"""Unit tests for app.core.security (no database needed)."""

import pytest

from app.core.security import (
    PASSWORD_MAX_LENGTH,
    generate_csrf_token,
    generate_session_token,
    hash_password,
    hash_token,
    normalize_email,
    password_needs_rehash,
    validate_password_policy,
    verify_csrf_token,
    verify_dummy_password,
    verify_password,
)

GOOD_PASSWORD = "Tr0ub4dor&3-horse"


# ---- hashing ----

def test_hash_is_argon2id_and_never_contains_the_password():
    hashed = hash_password(GOOD_PASSWORD)
    assert hashed.startswith("$argon2id$")
    assert GOOD_PASSWORD not in hashed


def test_same_password_gives_different_hashes_because_of_salt():
    assert hash_password(GOOD_PASSWORD) != hash_password(GOOD_PASSWORD)


def test_verify_accepts_correct_and_rejects_wrong_password():
    hashed = hash_password(GOOD_PASSWORD)
    assert verify_password(GOOD_PASSWORD, hashed) is True
    assert verify_password("wrong-password", hashed) is False


@pytest.mark.parametrize("bad_hash", ["", "not-a-hash", "$argon2id$garbage"])
def test_verify_returns_false_for_malformed_hash(bad_hash):
    assert verify_password(GOOD_PASSWORD, bad_hash) is False


def test_fresh_hash_does_not_need_rehash():
    assert password_needs_rehash(hash_password(GOOD_PASSWORD)) is False


def test_malformed_hash_needs_rehash():
    assert password_needs_rehash("not-a-hash") is True


def test_dummy_verification_runs_and_returns_nothing():
    assert verify_dummy_password("anything") is None


# ---- password policy ----

def test_good_password_has_no_problems():
    assert validate_password_policy(GOOD_PASSWORD, email="alex@example.com") == []


def test_too_short_password_is_rejected():
    assert validate_password_policy("abc1234") != []


def test_exactly_minimum_length_is_allowed():
    assert validate_password_policy("kx9#Lm2q") == []


def test_too_long_password_is_rejected():
    assert validate_password_policy("a1" * (PASSWORD_MAX_LENGTH // 2 + 1)) != []


def test_whitespace_only_password_is_rejected():
    assert validate_password_policy(" " * 10) != []


@pytest.mark.parametrize("common", ["password", "12345678", "QWERTY123", "iloveyou"])
def test_common_passwords_are_rejected_case_insensitively(common):
    assert validate_password_policy(common) != []


def test_password_equal_to_email_or_its_local_part_is_rejected():
    assert validate_password_policy("alex.user@example.com", email="alex.user@example.com") != []
    assert validate_password_policy("alexander99", email="Alexander99@example.com") != []


# ---- email ----

def test_normalize_email_trims_and_lowercases():
    assert normalize_email("  Alex@Example.COM ") == "alex@example.com"


# ---- session tokens ----

def test_session_tokens_are_unique_and_long_enough():
    tokens = {generate_session_token() for _ in range(50)}
    assert len(tokens) == 50
    assert all(len(token) >= 40 for token in tokens)


def test_hash_token_is_deterministic_64_hex_chars():
    digest = hash_token("abc")
    assert digest == hash_token("abc")
    assert len(digest) == 64
    int(digest, 16)  # raises ValueError if it is not hexadecimal
    assert digest != hash_token("abd")


# ---- CSRF ----

def test_csrf_token_is_valid_for_its_session_and_secret():
    token = generate_csrf_token("session-1", "secret-key")
    assert verify_csrf_token(token, "session-1", "secret-key") is True


def test_csrf_token_is_bound_to_the_session():
    token = generate_csrf_token("session-1", "secret-key")
    assert verify_csrf_token(token, "session-2", "secret-key") is False


def test_csrf_token_is_bound_to_the_secret():
    token = generate_csrf_token("session-1", "secret-key")
    assert verify_csrf_token(token, "session-1", "other-secret") is False


@pytest.mark.parametrize("candidate", [None, "", "tampered"])
def test_missing_or_tampered_csrf_token_is_rejected(candidate):
    assert verify_csrf_token(candidate, "session-1", "secret-key") is False