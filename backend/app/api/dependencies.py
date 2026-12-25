from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.permissions import role_has_permission
from app.core.security import InvalidAccessToken, decode_access_token
from app.db.models import User
from app.db.session import get_db

bearer_scheme = HTTPBearer(auto_error=False, description="Short-lived access token")


def _unauthorized(message: str = "Authentication credentials are invalid or expired.") -> AppError:
    return AppError(
        status_code=401,
        code="UNAUTHORIZED",
        message=message,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized("Authentication is required.")

    try:
        claims = decode_access_token(credentials.credentials)
    except InvalidAccessToken:
        raise _unauthorized() from None

    user = db.get(User, claims.sub)
    if user is None or not user.is_active:
        raise _unauthorized()
    # A password change increments token_version and invalidates older tokens.
    if user.token_version != claims.ver:
        raise _unauthorized()
    if user.role != claims.role:
        raise _unauthorized()
    return user


def require_permission(permission: str):
    """Route-level authorization check backed by the central role table."""

    def dependency(current_user: User = Depends(get_current_user)) -> User:
        if not role_has_permission(current_user.role, permission):
            raise AppError(
                status_code=403,
                code="FORBIDDEN",
                message="You do not have permission to perform this action.",
            )
        return current_user

    return dependency


def verify_cookie_origin(request: Request) -> None:
    """CSRF defence for cookie-authenticated state-changing endpoints.

    Browsers send an Origin header on cross-site and same-site POST requests.
    Reject unknown origins. In production an Origin header is mandatory; in
    development/test, non-browser clients without Origin are allowed.
    """
    settings = get_settings()
    origin = request.headers.get("origin")
    if origin:
        if origin.rstrip("/") not in settings.frontend_origin_list:
            raise AppError(
                status_code=403,
                code="ORIGIN_NOT_ALLOWED",
                message="This request origin is not allowed.",
            )
        return
    if settings.is_production:
        raise AppError(
            status_code=403,
            code="ORIGIN_REQUIRED",
            message="An Origin header is required for this request.",
        )
