import re
from typing import Literal

from pydantic import EmailStr, Field, field_validator

from app.core.security import (
    MAX_PASSWORD_LENGTH,
    normalize_email,
    validate_password_strength,
)
from app.schemas.account import UserSummary
from app.schemas.common import RequestModel

USERNAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{2,31}$")
USERNAME_HELP = "Username must be 3-32 characters: lowercase letters, numbers, or underscores, starting with a letter."


def _validate_username(value: str) -> str:
    if not USERNAME_PATTERN.fullmatch(value):
        raise ValueError(USERNAME_HELP)
    return value


class SignupRequest(RequestModel):
    email: EmailStr
    username: str
    password: str
    confirm_password: str

    @field_validator("email", mode="before")
    @classmethod
    def _normalize_email(cls, value: str) -> str:
        return normalize_email(value) if isinstance(value, str) else value

    @field_validator("username", mode="before")
    @classmethod
    def _normalize_username(cls, value: str) -> str:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("username")
    @classmethod
    def _username_policy(cls, value: str) -> str:
        return _validate_username(value)

    @field_validator("password")
    @classmethod
    def _password_policy(cls, value: str) -> str:
        return validate_password_strength(value)

    @field_validator("confirm_password")
    @classmethod
    def _confirm_not_empty(cls, value: str) -> str:
        if not value:
            raise ValueError("Please confirm your password.")
        return value


class LoginRequest(RequestModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)

    @field_validator("email", mode="before")
    @classmethod
    def _normalize_email(cls, value: str) -> str:
        return normalize_email(value) if isinstance(value, str) else value


class ChangePasswordRequest(RequestModel):
    current_password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)
    new_password: str
    confirm_new_password: str

    @field_validator("new_password")
    @classmethod
    def _password_policy(cls, value: str) -> str:
        return validate_password_strength(value)

    @field_validator("confirm_new_password")
    @classmethod
    def _confirm_not_empty(cls, value: str) -> str:
        if not value:
            raise ValueError("Please confirm your new password.")
        return value


class AuthResponse(RequestModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserSummary


class SignupResponse(RequestModel):
    user: UserSummary


class LogoutResponse(RequestModel):
    status: Literal["ok"] = "ok"
