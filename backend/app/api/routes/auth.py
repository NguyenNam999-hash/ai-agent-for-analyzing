from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import require_permission, verify_cookie_origin
from app.core.config import get_settings
from app.core.security import clear_refresh_cookie, set_refresh_cookie
from app.db.models import User
from app.db.session import get_db
from app.schemas.account import UserSummary
from app.schemas.auth import (
    AuthResponse,
    ChangePasswordRequest,
    LoginRequest,
    LogoutResponse,
    SignupRequest,
    SignupResponse,
)
from app.services import auth_service

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _user_agent(request: Request) -> str | None:
    return request.headers.get("user-agent")


def _auth_response(issued: auth_service.IssuedSession) -> AuthResponse:
    return AuthResponse(
        access_token=issued.access_token,
        expires_in=issued.expires_in,
        user=UserSummary.model_validate(issued.user),
    )


@router.post(
    "/signup",
    response_model=SignupResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(verify_cookie_origin)],
)
def signup(payload: SignupRequest, db: Session = Depends(get_db)) -> SignupResponse:
    user = auth_service.signup(db, payload)
    return SignupResponse(user=UserSummary.model_validate(user))


@router.post("/login", response_model=AuthResponse, dependencies=[Depends(verify_cookie_origin)])
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthResponse:
    issued = auth_service.login(db, payload, user_agent=_user_agent(request))
    set_refresh_cookie(response, issued.refresh_token)
    return _auth_response(issued)


@router.post("/refresh", response_model=AuthResponse, dependencies=[Depends(verify_cookie_origin)])
def refresh(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthResponse:
    settings = get_settings()
    raw_token = request.cookies.get(settings.refresh_cookie_name)
    issued = auth_service.rotate_refresh_session(db, raw_token, user_agent=_user_agent(request))
    set_refresh_cookie(response, issued.refresh_token)
    return _auth_response(issued)


@router.post("/logout", response_model=LogoutResponse, dependencies=[Depends(verify_cookie_origin)])
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> LogoutResponse:
    settings = get_settings()
    raw_token = request.cookies.get(settings.refresh_cookie_name)
    auth_service.revoke_refresh_session(db, raw_token)
    clear_refresh_cookie(response)
    return LogoutResponse()


@router.post(
    "/change-password",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def change_password(
    payload: ChangePasswordRequest,
    response: Response,
    current_user: User = Depends(require_permission("account:change_password")),
    db: Session = Depends(get_db),
) -> Response:
    auth_service.change_password(db, current_user, payload)
    # All refresh sessions were revoked, so remove the now-invalid cookie too.
    clear_refresh_cookie(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response
