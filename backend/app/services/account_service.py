from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import User


def get_account(db: Session, user_id) -> User | None:
    """Load fresh account data instead of trusting cached token claims."""
    return db.scalar(select(User).where(User.id == user_id))
