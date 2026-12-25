from sqlalchemy import select

from app.core.permissions import Role
from app.core.security import hash_password
from app.db.models import User
from app.db.session import SessionLocal
from tests.helpers import STRONG_PASSWORD, bearer, login, signup, signup_and_login


def _create_user(email: str, username: str, role: Role) -> None:
    with SessionLocal() as db:
        db.add(
            User(
                email=email,
                username=username,
                password_hash=hash_password(STRONG_PASSWORD),
                role=role,
                is_active=True,
            )
        )
        db.commit()


def test_account_endpoint_rejects_unauthenticated_requests(client):
    response = client.get("/api/account/me")
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "UNAUTHORIZED"
    assert response.headers["www-authenticate"] == "Bearer"


def test_account_endpoint_returns_profile_without_secrets(client):
    token = signup_and_login(client)
    response = client.get("/api/account/me", headers=bearer(token))
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"id", "email", "username", "role", "created_at"}
    assert body["email"] == "user@example.com"
    assert body["username"] == "example_user"
    assert body["role"] == "manager"
    serialized = response.text.lower()
    for forbidden in ("password", "hash", "token", "secret"):
        assert forbidden not in serialized


def test_account_endpoint_reflects_database_changes_not_stale_token(client):
    token = signup_and_login(client)
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == "user@example.com"))
        user.username = "renamed_user"
        db.commit()
    response = client.get("/api/account/me", headers=bearer(token))
    assert response.status_code == 200
    assert response.json()["username"] == "renamed_user"


def test_manager_and_admin_have_identical_template_access(client):
    signup(client, email="manager@example.com", username="manager_user")
    _create_user("admin@example.com", "admin_user", Role.ADMIN)

    for email, role, new_password in (
        ("manager@example.com", "manager", "ManagerNewPassword1!"),
        ("admin@example.com", "admin", "AdminNewPassword123!"),
    ):
        signed_in = login(client, email=email, password=STRONG_PASSWORD)
        assert signed_in.status_code == 200
        assert signed_in.json()["user"]["role"] == role
        token = signed_in.json()["access_token"]

        me = client.get("/api/account/me", headers=bearer(token))
        assert me.status_code == 200
        assert me.json()["role"] == role
        refreshed = client.post("/api/auth/refresh")
        assert refreshed.status_code == 200
        assert refreshed.json()["user"]["role"] == role

        # Both roles can change their password through the same endpoint.
        changed = client.post(
            "/api/auth/change-password",
            headers=bearer(token),
            json={
                "current_password": STRONG_PASSWORD,
                "new_password": new_password,
                "confirm_new_password": new_password,
            },
        )
        assert changed.status_code == 204


def test_invalid_bearer_token_is_rejected(client):
    for header in ("Bearer not-a-jwt", "Basic dXNlcjpwYXNz", "Bearer "):
        response = client.get("/api/account/me", headers={"Authorization": header})
        assert response.status_code == 401, header
        assert response.json()["detail"]["code"] == "UNAUTHORIZED"


def test_unknown_route_uses_error_shape(client):
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    body = response.json()
    assert body["detail"]["code"] == "NOT_FOUND"
    assert isinstance(body["detail"]["message"], str)


def test_health_endpoint_is_public(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
