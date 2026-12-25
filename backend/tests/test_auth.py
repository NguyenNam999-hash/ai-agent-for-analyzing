import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.core.security import hash_refresh_token, verify_password
from app.db.models import RefreshTokenSession, User
from app.db.session import SessionLocal
from tests.helpers import (
    NEW_PASSWORD,
    STRONG_PASSWORD,
    bearer,
    current_refresh_cookie,
    login,
    refresh_with_raw_token,
    signup,
    signup_and_login,
)


def _user(email: str = "user@example.com") -> User:
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
        assert user is not None
        return user


def _sessions(user_id) -> list[RefreshTokenSession]:
    resolved_id = user_id if isinstance(user_id, uuid.UUID) else uuid.UUID(str(user_id))
    with SessionLocal() as db:
        return list(
            db.scalars(
                select(RefreshTokenSession)
                .where(RefreshTokenSession.user_id == resolved_id)
                .order_by(RefreshTokenSession.created_at)
            )
        )


# --- Signup -----------------------------------------------------------------


def test_signup_succeeds_with_valid_data(client):
    response = signup(client)
    assert response.status_code == 201
    body = response.json()
    assert body["user"]["email"] == "user@example.com"
    assert body["user"]["username"] == "example_user"
    assert body["user"]["role"] == "manager"
    assert "password" not in body["user"]
    assert "password_hash" not in body["user"]
    assert "set-cookie" not in response.headers


def test_signup_normalizes_email_and_username(client):
    response = signup(client, email="  User@Example.COM ", username="  Example_User ")
    assert response.status_code == 201
    assert response.json()["user"]["email"] == "user@example.com"
    assert response.json()["user"]["username"] == "example_user"


def test_signup_rejects_invalid_email(client):
    response = signup(client, email="not-an-email")
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "VALIDATION_ERROR"
    assert "email" in response.json()["detail"]["fields"]


def test_signup_rejects_mismatched_passwords(client):
    response = signup(client, confirm_password="DifferentPassword123!")
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "PASSWORD_MISMATCH"
    assert response.json()["detail"]["fields"]["confirm_password"]


def test_signup_rejects_weak_password(client):
    response = signup(client, password="short", confirm_password="short")
    assert response.status_code == 422
    assert "password" in response.json()["detail"]["fields"]


def test_signup_rejects_invalid_username(client):
    response = signup(client, username="Bad Name!")
    assert response.status_code == 422
    assert "username" in response.json()["detail"]["fields"]


def test_signup_rejects_duplicate_email(client):
    assert signup(client).status_code == 201
    response = signup(client, username="other_user")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "EMAIL_TAKEN"


def test_signup_rejects_duplicate_username(client):
    assert signup(client).status_code == 201
    response = signup(client, email="other@example.com")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "USERNAME_TAKEN"


def test_signup_cannot_assign_admin_role(client):
    payload = {
        "email": "sneaky@example.com",
        "username": "sneaky_user",
        "password": STRONG_PASSWORD,
        "confirm_password": STRONG_PASSWORD,
        "role": "admin",
    }
    response = client.post("/api/auth/signup", json=payload)
    assert response.status_code == 422
    assert client.get("/api/account/me").status_code == 401
    assert signup(client, email="sneaky@example.com", username="sneaky_user").status_code == 201
    assert _user("sneaky@example.com").role.value == "manager"


def test_password_is_stored_as_argon2_hash(client):
    assert signup(client).status_code == 201
    user = _user()
    assert user.password_hash != STRONG_PASSWORD
    assert user.password_hash.startswith("$argon2")
    assert STRONG_PASSWORD not in user.password_hash
    assert verify_password(STRONG_PASSWORD, user.password_hash)
    assert not verify_password("WrongPassword123!", user.password_hash)


# --- Login ------------------------------------------------------------------


def test_login_succeeds_and_sets_httponly_refresh_cookie(client):
    signup(client)
    response = login(client)
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 900
    assert body["access_token"]
    assert body["user"]["email"] == "user@example.com"
    assert body["user"]["role"] == "manager"
    # Refresh token never appears in JSON, only in the cookie.
    assert "refresh_token" not in body
    raw_cookie = current_refresh_cookie(client)
    assert raw_cookie and raw_cookie not in response.text

    set_cookie = response.headers["set-cookie"]
    assert "HttpOnly" in set_cookie
    assert "Path=/api/auth" in set_cookie
    assert "samesite=lax" in set_cookie.lower()
    assert "Max-Age=1209600" in set_cookie
    assert "Secure" not in set_cookie  # COOKIE_SECURE=false in tests

    # Database stores only the hash, never the raw token.
    sessions = _sessions(body["user"]["id"])
    assert len(sessions) == 1
    assert sessions[0].token_hash == hash_refresh_token(raw_cookie)
    assert sessions[0].token_hash != raw_cookie
    assert sessions[0].ip_address is None


def test_login_fails_with_incorrect_password_using_generic_message(client):
    signup(client)
    wrong_password = login(client, password="WrongPassword123!")
    unknown_email = login(client, email="nobody@example.com", password="WrongPassword123!")
    assert wrong_password.status_code == 401
    assert unknown_email.status_code == 401
    assert wrong_password.json()["detail"]["code"] == "INVALID_CREDENTIALS"
    assert wrong_password.json()["detail"] == unknown_email.json()["detail"]
    assert wrong_password.json()["detail"]["message"] == "Invalid email or password."
    assert "set-cookie" not in wrong_password.headers


def test_login_rejects_inactive_account(client):
    signup(client)
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == "user@example.com"))
        user.is_active = False
        db.commit()
    assert login(client).status_code == 401


# --- Refresh rotation -------------------------------------------------------


def test_refresh_succeeds_and_rotates_token(client):
    signup(client)
    first_login = login(client)
    old_token = current_refresh_cookie(client)
    user_id = first_login.json()["user"]["id"]

    response = client.post("/api/auth/refresh")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["access_token"]
    assert body["user"]["id"] == user_id
    new_token = current_refresh_cookie(client)
    assert new_token and new_token != old_token

    sessions = {s.token_hash: s for s in _sessions(user_id)}
    old_session = sessions[hash_refresh_token(old_token)]
    new_session = sessions[hash_refresh_token(new_token)]
    assert old_session.revoked_at is not None
    assert old_session.replaced_by_session_id == new_session.id
    assert new_session.revoked_at is None

    # New access token works for protected routes.
    assert client.get("/api/account/me", headers=bearer(body["access_token"])).status_code == 200


def test_refresh_without_cookie_is_rejected(client):
    response = client.post("/api/auth/refresh")
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "INVALID_REFRESH_TOKEN"


def test_reuse_of_rotated_refresh_token_is_rejected_and_revokes_sessions(client):
    signup(client)
    login(client)
    old_token = current_refresh_cookie(client)
    user_id = _user().id
    assert client.post("/api/auth/refresh").status_code == 200
    new_token = current_refresh_cookie(client)

    replay = refresh_with_raw_token(client, old_token)
    assert replay.status_code == 401
    assert replay.json()["detail"]["code"] == "INVALID_REFRESH_TOKEN"
    assert "Max-Age=0" in replay.headers["set-cookie"]

    # Reuse detection revoked the replacement session too.
    active = [s for s in _sessions(user_id) if s.revoked_at is None]
    assert active == []
    assert refresh_with_raw_token(client, new_token).status_code == 401


def test_expired_refresh_token_is_rejected(client):
    signup(client)
    login(client)
    raw_token = current_refresh_cookie(client)
    with SessionLocal() as db:
        session = db.scalar(
            select(RefreshTokenSession).where(RefreshTokenSession.token_hash == hash_refresh_token(raw_token))
        )
        session.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()

    response = refresh_with_raw_token(client, raw_token)
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "INVALID_REFRESH_TOKEN"
    assert "Max-Age=0" in response.headers["set-cookie"]
    with SessionLocal() as db:
        session = db.scalar(
            select(RefreshTokenSession).where(RefreshTokenSession.token_hash == hash_refresh_token(raw_token))
        )
        assert session.revoked_at is not None


def test_refresh_rejects_unknown_token(client):
    response = refresh_with_raw_token(client, "not-a-real-token")
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "INVALID_REFRESH_TOKEN"


# --- Logout -----------------------------------------------------------------


def test_logout_revokes_current_session_and_clears_cookie(client):
    signup(client)
    login(client)
    raw_token = current_refresh_cookie(client)
    user_id = _user().id

    response = client.post("/api/auth/logout")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    set_cookie = response.headers["set-cookie"]
    assert "Max-Age=0" in set_cookie
    assert "Path=/api/auth" in set_cookie
    assert "HttpOnly" in set_cookie
    assert current_refresh_cookie(client) is None

    sessions = _sessions(user_id)
    assert len(sessions) == 1 and sessions[0].revoked_at is not None
    assert refresh_with_raw_token(client, raw_token).status_code == 401


def test_logout_is_idempotent_without_cookie(client):
    response = client.post("/api/auth/logout")
    assert response.status_code == 200
    assert "Max-Age=0" in response.headers["set-cookie"]


# --- Change password --------------------------------------------------------


def test_change_password_rejects_incorrect_current_password(client):
    token = signup_and_login(client)
    response = client.post(
        "/api/auth/change-password",
        headers=bearer(token),
        json={
            "current_password": "WrongCurrent123!",
            "new_password": NEW_PASSWORD,
            "confirm_new_password": NEW_PASSWORD,
        },
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "INVALID_CURRENT_PASSWORD"
    assert _user().password_hash and verify_password(STRONG_PASSWORD, _user().password_hash)


def test_change_password_rejects_mismatched_confirmation(client):
    token = signup_and_login(client)
    response = client.post(
        "/api/auth/change-password",
        headers=bearer(token),
        json={
            "current_password": STRONG_PASSWORD,
            "new_password": NEW_PASSWORD,
            "confirm_new_password": "MismatchPassword789!",
        },
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "PASSWORD_MISMATCH"


def test_change_password_rejects_weak_new_password(client):
    token = signup_and_login(client)
    response = client.post(
        "/api/auth/change-password",
        headers=bearer(token),
        json={"current_password": STRONG_PASSWORD, "new_password": "weak", "confirm_new_password": "weak"},
    )
    assert response.status_code == 422
    assert "new_password" in response.json()["detail"]["fields"]


def test_change_password_updates_hash_revokes_sessions_and_invalidates_access_tokens(client):
    signup(client)
    first_login = login(client)
    user_id = _user().id
    old_access_token = first_login.json()["access_token"]
    # A second device/session must also be revoked.
    second = login(client)
    assert second.status_code == 200
    second_refresh_token = current_refresh_cookie(client)
    assert second_refresh_token
    assert len([s for s in _sessions(user_id) if s.revoked_at is None]) == 2

    response = client.post(
        "/api/auth/change-password",
        headers=bearer(old_access_token),
        json={
            "current_password": STRONG_PASSWORD,
            "new_password": NEW_PASSWORD,
            "confirm_new_password": NEW_PASSWORD,
        },
    )
    assert response.status_code == 204
    assert response.content == b""
    assert "Max-Age=0" in response.headers["set-cookie"]

    user = _user()
    assert verify_password(NEW_PASSWORD, user.password_hash)
    assert not verify_password(STRONG_PASSWORD, user.password_hash)
    assert user.token_version == 1
    assert [s for s in _sessions(user_id) if s.revoked_at is None] == []

    # Old access tokens stop working immediately.
    assert client.get("/api/account/me", headers=bearer(old_access_token)).status_code == 401
    # The second device's refresh token no longer works either.
    assert refresh_with_raw_token(client, second_refresh_token).status_code == 401
    # Old password no longer logs in.
    assert login(client, password=STRONG_PASSWORD).status_code == 401
    # New password logs in.
    new_login = login(client, password=NEW_PASSWORD)
    assert new_login.status_code == 200
    assert client.get("/api/account/me", headers=bearer(new_login.json()["access_token"])).status_code == 200


def test_change_password_requires_authentication(client):
    response = client.post(
        "/api/auth/change-password",
        json={
            "current_password": STRONG_PASSWORD,
            "new_password": NEW_PASSWORD,
            "confirm_new_password": NEW_PASSWORD,
        },
    )
    assert response.status_code == 401


def test_change_password_rejects_reusing_current_password(client):
    token = signup_and_login(client)
    response = client.post(
        "/api/auth/change-password",
        headers=bearer(token),
        json={
            "current_password": STRONG_PASSWORD,
            "new_password": STRONG_PASSWORD,
            "confirm_new_password": STRONG_PASSWORD,
        },
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "PASSWORD_REUSE"


def test_only_one_refresh_session_per_login(client):
    signup(client)
    user_id = _user().id
    for _ in range(3):
        assert login(client).status_code == 200
    with SessionLocal() as db:
        count = db.scalar(
            select(func.count()).select_from(RefreshTokenSession).where(RefreshTokenSession.user_id == user_id)
        )
    assert count == 3
