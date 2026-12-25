import os
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Configure an isolated test environment BEFORE importing the application.
_TEST_DIR = tempfile.mkdtemp(prefix="lattice-tests-")
os.environ["APP_ENV"] = "test"
os.environ["SECRET_KEY"] = "test-only-secret-key-0123456789abcdefghijklmnopqrstuvwxyz"
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", f"sqlite+pysqlite:///{Path(_TEST_DIR) / 'test.db'}"
)
os.environ["FRONTEND_ORIGINS"] = "http://localhost:5173,http://localhost:3000"
os.environ["COOKIE_SECURE"] = "false"
os.environ["COOKIE_SAMESITE"] = "lax"
os.environ["ACCESS_TOKEN_EXPIRE_MINUTES"] = "15"
os.environ["REFRESH_TOKEN_EXPIRE_DAYS"] = "14"
os.environ["LOG_LEVEL"] = "WARNING"

from app.core.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app.db.base import Base  # noqa: E402
from app.db.session import engine  # noqa: E402
from app.main import app  # noqa: E402

ORIGIN = "http://localhost:5173"


@pytest.fixture(autouse=True)
def fresh_database():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client():
    with TestClient(app, base_url="http://testserver", raise_server_exceptions=False) as test_client:
        test_client.headers.update({"Origin": ORIGIN})
        yield test_client
