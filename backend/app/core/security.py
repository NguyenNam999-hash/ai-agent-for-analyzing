import hashlib
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from fastapi import Response
from pwdlib import PasswordHash
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from app.core.config import get_settings
from app.core.permissions import Role

_password_hash = PasswordHash.recommended()

# A valid Argon2 hash used to equalize verification time for unknown accounts.
_DUMMY_HASH = _password_hash.hash("dummy-password-for-timing-equalization")

TOKEN_TYPE_ACCESS = "access"
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def utcnow() -> datetime:
    return datetime.now(UTC)


def normalize_email(email: str) -> str:
    return email.strip().lower()


def hash_password(password: str) -> str:
    return _password_hash.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _password_hash.verify(password, password_hash)
    except Exception:  # malformed/unknown hashes must fail closed
        return False


def verify_dummy_password(password: str) -> None:
    """Burn comparable CPU time when an account does not exist."""
    verify_password(password, _DUMMY_HASH)


def password_policy_errors(password: str) -> list[str]:
    errors: list[str] = []
    if len(password) < MIN_PASSWORD_LENGTH:
        errors.append(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.")
    if len(password) > MAX_PASSWORD_LENGTH:
        errors.append(f"Password must be {MAX_PASSWORD_LENGTH} characters or fewer.")
    if not re.search(r"[A-Z]", password):
        errors.append("Password must include an uppercase letter.")
    if not re.search(r"[a-z]", password):
        errors.append("Password must include a lowercase letter.")
    if not re.search(r"\d", password):
        errors.append("Password must include a number.")
    if not re.search(r"[^A-Za-z0-9\s]", password):
        errors.append("Password must include a symbol.")
    return errors


def validate_password_strength(password: str) -> str:
    errors = password_policy_errors(password)
    if errors:
        raise ValueError(" ".join(errors))
    return password


def generate_refresh_token() -> str:
    return secrets.token_urlsafe(64)


def hash_refresh_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class InvalidAccessToken(Exception):
    """Raised when an access token is malformed, expired, or otherwise invalid."""


class AccessTokenClaims(BaseModel):
    model_config = ConfigDict(extra="ignore")

    sub: uuid.UUID
    type: str
    role: Role
    ver: int
    jti: str
    iat: int
    exp: int

    @field_validator("type")
    @classmethod
    def _must_be_access(cls, value: str) -> str:
        if value != TOKEN_TYPE_ACCESS:
            raise ValueError("Unexpected token type.")
        return value


@dataclass(frozen=True)
class AccessToken:
    token: str
    expires_in: int


def create_access_token(
    *,
    user_id: uuid.UUID,
    role: Role,
    token_version: int,
    expires_delta: timedelta | None = None,
) -> AccessToken:
    settings = get_settings()
    now = utcnow()
    lifetime = expires_delta or timedelta(minutes=settings.access_token_expire_minutes)
    expires_at = now + lifetime
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "type": TOKEN_TYPE_ACCESS,
        "role": role.value,
        "ver": token_version,
        "jti": uuid.uuid4().hex,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    token = jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)
    return AccessToken(token=token, expires_in=max(0, int(lifetime.total_seconds())))


REFRESH_COOKIE_PATH = "/api/auth"


def _refresh_cookie_options() -> dict[str, Any]:
    settings = get_settings()
    options: dict[str, Any] = {
        "key": settings.refresh_cookie_name,
        "httponly": True,
        "secure": settings.cookie_secure,
        "samesite": settings.cookie_samesite,
        "path": REFRESH_COOKIE_PATH,
    }
    if settings.cookie_domain:
        options["domain"] = settings.cookie_domain
    return options


def set_refresh_cookie(response: Response, raw_refresh_token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        value=raw_refresh_token,
        max_age=settings.refresh_cookie_max_age,
        **_refresh_cookie_options(),
    )


def clear_refresh_cookie(response: Response) -> None:
    # delete_cookie uses matching path/domain/secure/samesite attributes.
    response.delete_cookie(**_refresh_cookie_options())


def decode_access_token(token: str) -> AccessTokenClaims:
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["exp", "iat", "sub", "type", "role", "ver", "jti"]},
        )
        return AccessTokenClaims.model_validate(payload)
    except (jwt.PyJWTError, ValidationError, ValueError) as exc:
        raise InvalidAccessToken("Invalid or expired access token.") from exc
