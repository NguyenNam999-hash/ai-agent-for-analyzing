from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.dependencies import require_permission
from app.db.models import User
from app.db.session import get_db
from app.schemas.account import AccountResponse
from app.services import account_service

router = APIRouter(prefix="/api/account", tags=["account"])


@router.get("/me", response_model=AccountResponse)
def read_me(
    current_user: User = Depends(require_permission("account:read")),
    db: Session = Depends(get_db),
) -> AccountResponse:
    # Reload from the database so callers never receive stale token claims.
    user = account_service.get_account(db, current_user.id)
    if user is None:  # pragma: no cover - the auth dependency already loaded it
        raise RuntimeError("Authenticated user disappeared mid-request.")
    return AccountResponse.model_validate(user)
