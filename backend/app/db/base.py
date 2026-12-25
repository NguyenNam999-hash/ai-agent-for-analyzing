from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


# Import models so that Alembic and metadata creation see every table.
from app.db.models import analytics, refresh_token_session, user  # noqa: E402,F401
