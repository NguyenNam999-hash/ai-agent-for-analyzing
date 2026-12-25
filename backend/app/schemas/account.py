import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.core.permissions import Role


class UserSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    username: str
    role: Role


class AccountResponse(UserSummary):
    created_at: datetime
