"""Request and response models for the authentication endpoints.

IMPORTANT: a message raised from a validator here is sent to the client by
app/core/errors.py, so it must be FIXED text and never contain the submitted value
(otherwise a password or email could be echoed back).
"""

import re
import uuid

from pydantic import BaseModel, ConfigDict, EmailStr, Field, ValidationInfo, field_validator

from app.core.security import PASSWORD_MAX_LENGTH, normalize_email, validate_password_policy

FULL_NAME_MAX_LENGTH = 120
EMAIL_MAX_LENGTH = 320

# ASCII control characters and the C1 range. Everything else (accents, non-Latin
# scripts, apostrophes, hyphens) is allowed so non-English names work.
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f-\x9f]")


class RegisterRequest(BaseModel):
    # Field order matters: the password validator reads the already-validated email.
    full_name: str
    email: EmailStr
    password: str

    @field_validator("full_name")
    @classmethod
    def _clean_full_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Full name is required.")
        if len(value) > FULL_NAME_MAX_LENGTH:
            raise ValueError(f"Full name must be at most {FULL_NAME_MAX_LENGTH} characters long.")
        if _CONTROL_CHARACTERS.search(value):
            raise ValueError("Full name contains invalid characters.")
        return value

    @field_validator("email", mode="before")
    @classmethod
    def _strip_email(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("email")
    @classmethod
    def _normalise_email(cls, value: str) -> str:
        return normalize_email(value)

    @field_validator("password")
    @classmethod
    def _check_password_policy(cls, value: str, info: ValidationInfo) -> str:
        problems = validate_password_policy(value, email=info.data.get("email"))
        if problems:
            raise ValueError(problems[0])  # fixed policy text, never the input
        return value


class LoginRequest(BaseModel):
    # The password policy is deliberately NOT applied at login, so tightening the
    # policy later never locks out existing users.
    email: str = Field(min_length=1, max_length=EMAIL_MAX_LENGTH)
    password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)

    @field_validator("email")
    @classmethod
    def _normalise_email(cls, value: str) -> str:
        return normalize_email(value)


class UserOut(BaseModel):
    """The only user fields the API ever returns."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    full_name: str
    email: str


class AuthResponse(BaseModel):
    user: UserOut