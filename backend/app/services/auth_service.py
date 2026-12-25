"""Authentication business logic.

Routes stay thin: they translate HTTP cookies and payloads, while this module
owns account creation, token rotation, revocation, and password changes.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.permissions import DEFAULT_SIGNUP_ROLE, Role
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    normalize_email,
    utcnow,
    verify_dummy_password,
    verify_password,
)
from app.db.models import RefreshTokenSession, User
from app.schemas.auth import ChangePasswordRequest, LoginRequest, SignupRequest

logger = logging.getLogger("app.auth")


@dataclass(frozen=True)
class IssuedSession:
    access_token: str
    refresh_token: str
    expires_in: int
    user: User


def _as_utc(value: datetime) -> datetime:
    # SQLite drops timezone info; Postgres preserves it. Normalize both.
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _invalid_refresh_error() -> AppError:
    return AppError(
        status_code=401,
        code="INVALID_REFRESH_TOKEN",
        message="Your session is invalid or has expired. Please sign in again.",
        headers={"WWW-Authenticate": "Bearer"},
        clear_refresh_cookie=True,
    )


def _new_refresh_session(
    *, user_id: uuid.UUID, raw_token: str, user_agent: str | None
) -> RefreshTokenSession:
    settings = get_settings()
    now = utcnow()
    return RefreshTokenSession(
        user_id=user_id,
        token_hash=hash_refresh_token(raw_token),
        expires_at=now + timedelta(days=settings.refresh_token_expire_days),
        created_at=now,
        user_agent=(user_agent or "")[:512] or None,
        ip_address=None,
    )


def _issue_for_user(db: Session, user: User, user_agent: str | None) -> IssuedSession:
    raw_refresh = generate_refresh_token()
    session = _new_refresh_session(user_id=user.id, raw_token=raw_refresh, user_agent=user_agent)
    db.add(session)
    db.commit()
    access = create_access_token(user_id=user.id, role=user.role, token_version=user.token_version)
    return IssuedSession(
        access_token=access.token, refresh_token=raw_refresh, expires_in=access.expires_in, user=user
    )


def signup(db: Session, data: SignupRequest) -> User:
    if data.password != data.confirm_password:
        raise AppError(
            status_code=400,
            code="PASSWORD_MISMATCH",
            message="Password and confirmation do not match.",
            fields={"confirm_password": "Passwords do not match."},
        )

    email = normalize_email(str(data.email))
    existing_email = db.scalar(select(User.id).where(User.email == email))
    if existing_email is not None:
        raise AppError(
            status_code=409,
            code="EMAIL_TAKEN",
            message="An account with this email already exists.",
            fields={"email": "This email is already registered."},
        )
    existing_username = db.scalar(select(User.id).where(User.username == data.username))
    if existing_username is not None:
        raise AppError(
            status_code=409,
            code="USERNAME_TAKEN",
            message="This username is already taken.",
            fields={"username": "This username is already taken."},
        )

    # Role is always assigned by the server. Public input can never set it.
    user = User(
        email=email,
        username=data.username,
        password_hash=hash_password(data.password),
        role=DEFAULT_SIGNUP_ROLE,
        is_active=True,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        # Handles concurrent signup races on the unique email/username indexes.
        db.rollback()
        raise AppError(
            status_code=409,
            code="ACCOUNT_CONFLICT",
            message="An account with this email or username already exists.",
        ) from None
    db.refresh(user)
    logger.info("user_signed_up", extra={"user_id": str(user.id), "role": user.role.value})
    return user


def authenticate(db: Session, data: LoginRequest) -> User | None:
    email = normalize_email(str(data.email))
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        verify_dummy_password(data.password)
        return None
    if not verify_password(data.password, user.password_hash):
        return None
    if not user.is_active:
        return None
    return user


def login(db: Session, data: LoginRequest, user_agent: str | None = None) -> IssuedSession:
    user = authenticate(db, data)
    if user is None:
        # Generic message avoids revealing whether the email exists.
        raise AppError(
            status_code=401,
            code="INVALID_CREDENTIALS",
            message="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    issued = _issue_for_user(db, user, user_agent)
    logger.info("user_logged_in", extra={"user_id": str(user.id)})
    return issued


def rotate_refresh_session(
    db: Session, raw_refresh_token: str | None, user_agent: str | None = None
) -> IssuedSession:
    if not raw_refresh_token:
        raise _invalid_refresh_error()

    token_hash = hash_refresh_token(raw_refresh_token)
    now = utcnow()
    # Row lock makes revocation and replacement atomic under Postgres.
    session = db.scalar(
        select(RefreshTokenSession).where(RefreshTokenSession.token_hash == token_hash).with_for_update()
    )
    if session is None:
        raise _invalid_refresh_error()

    if session.revoked_at is not None:
        if session.replaced_by_session_id is not None:
            # Reuse of an already-rotated token signals possible theft. Revoke
            # every active session for this user as a safe response.
            revoke_all_user_sessions(db, session.user_id, now)
            db.commit()
            logger.warning("refresh_token_reuse_detected", extra={"user_id": str(session.user_id)})
        raise _invalid_refresh_error()

    if _as_utc(session.expires_at) <= now:
        session.revoked_at = now
        db.commit()
        raise _invalid_refresh_error()

    user = db.get(User, session.user_id)
    if user is None or not user.is_active:
        session.revoked_at = now
        db.commit()
        raise _invalid_refresh_error()

    raw_new = generate_refresh_token()
    replacement = _new_refresh_session(user_id=user.id, raw_token=raw_new, user_agent=user_agent)
    db.add(replacement)
    db.flush()

    session.revoked_at = now
    session.replaced_by_session_id = replacement.id
    db.commit()

    access = create_access_token(user_id=user.id, role=user.role, token_version=user.token_version)
    logger.info("session_rotated", extra={"user_id": str(user.id)})
    return IssuedSession(
        access_token=access.token,
        refresh_token=raw_new,
        expires_in=access.expires_in,
        user=user,
    )


def revoke_refresh_session(db: Session, raw_refresh_token: str | None) -> None:
    if not raw_refresh_token:
        return
    token_hash = hash_refresh_token(raw_refresh_token)
    session = db.scalar(select(RefreshTokenSession).where(RefreshTokenSession.token_hash == token_hash))
    if session is None or session.revoked_at is not None:
        return
    session.revoked_at = utcnow()
    db.commit()
    logger.info("session_revoked", extra={"user_id": str(session.user_id)})


def revoke_all_user_sessions(db: Session, user_id: uuid.UUID, revoked_at=None) -> int:
    result = db.execute(
        update(RefreshTokenSession)
        .where(RefreshTokenSession.user_id == user_id, RefreshTokenSession.revoked_at.is_(None))
        .values(revoked_at=revoked_at or utcnow())
    )
    return result.rowcount or 0


def change_password(db: Session, user: User, data: ChangePasswordRequest) -> None:
    if data.new_password != data.confirm_new_password:
        raise AppError(
            status_code=400,
            code="PASSWORD_MISMATCH",
            message="New password and confirmation do not match.",
            fields={"confirm_new_password": "Passwords do not match."},
        )
    if not verify_password(data.current_password, user.password_hash):
        raise AppError(
            status_code=400,
            code="INVALID_CURRENT_PASSWORD",
            message="Current password is incorrect.",
            fields={"current_password": "Current password is incorrect."},
        )
    if data.current_password == data.new_password:
        raise AppError(
            status_code=400,
            code="PASSWORD_REUSE",
            message="New password must be different from the current password.",
            fields={"new_password": "Choose a password you have not just used."},
        )

    now = utcnow()
    user.password_hash = hash_password(data.new_password)
    # Invalidate every access token and every refresh session for this user.
    user.token_version += 1
    user.updated_at = now
    revoke_all_user_sessions(db, user.id, now)
    db.commit()
    logger.info("password_changed", extra={"user_id": str(user.id)})


def provision_user(
    db: Session, *, email: str, username: str, password: str, role: Role
) -> User:
    """Administrative provisioning helper used only by the server-side CLI."""
    normalized_email = normalize_email(email)
    if db.scalar(select(User.id).where(User.email == normalized_email)) is not None:
        raise ValueError("Email already exists.")
    if db.scalar(select(User.id).where(User.username == username)) is not None:
        raise ValueError("Username already exists.")
    user = User(
        email=normalized_email,
        username=username,
        password_hash=hash_password(password),
        role=role,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user
