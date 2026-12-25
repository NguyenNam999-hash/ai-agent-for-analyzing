from datetime import timedelta

from pydantic import ValidationError

from app.core.config import Settings
from app.core.permissions import PERMISSIONS, Role, permissions_for, role_has_permission
from app.core.security import (
    InvalidAccessToken,
    create_access_token,
    decode_access_token,
    hash_password,
    hash_refresh_token,
    password_policy_errors,
    verify_password,
)
from app.schemas.auth import SignupRequest
from tests.helpers import STRONG_PASSWORD, bearer, current_refresh_cookie, login, signup


def _signup(**overrides) -> SignupRequest:
    payload = {
        "email": "user@example.com",
        "username": "example_user",
        "password": STRONG_PASSWORD,
        "confirm_password": STRONG_PASSWORD,
    }
    payload.update(overrides)
    return SignupRequest(**payload)


def test_password_hashes_use_unique_salts():
    first = hash_password(STRONG_PASSWORD)
    second = hash_password(STRONG_PASSWORD)
    assert first != second
    assert verify_password(STRONG_PASSWORD, first)
    assert verify_password(STRONG_PASSWORD, second)
    assert not verify_password("DifferentPassword1!", first)


def test_password_policy_requires_length_and_character_classes():
    assert password_policy_errors(STRONG_PASSWORD) == []
    missing_upper = password_policy_errors("weakpassword123!")
    assert any("uppercase" in message for message in missing_upper)
    assert any("lowercase" in m for m in password_policy_errors("WEAKPASSWORD123!"))
    assert any("number" in m for m in password_policy_errors("WeakPassword!!!!"))
    assert any("symbol" in m for m in password_policy_errors("WeakPassword1234"))
    assert any("12 characters" in m for m in password_policy_errors("Short1!"))


def test_signup_schema_rejects_extra_fields_like_role():
    try:
        _signup(role="admin")
    except ValidationError as exc:
        assert any(error["loc"] == ("role",) for error in exc.errors())
    else:  # pragma: no cover
        raise AssertionError("Extra role field was accepted.")


def test_access_token_round_trip_and_claims():
    import uuid

    from app.core.security import utcnow

    user_id = uuid.uuid4()
    token = create_access_token(user_id=user_id, role=Role.MANAGER, token_version=3)
    claims = decode_access_token(token.token)
    assert claims.sub == user_id
    assert claims.type == "access"
    assert claims.role == Role.MANAGER
    assert claims.ver == 3
    assert claims.jti
    assert claims.exp > int(utcnow().timestamp())


def test_expired_access_token_is_rejected():
    import uuid

    token = create_access_token(
        user_id=uuid.uuid4(), role=Role.MANAGER, token_version=0, expires_delta=timedelta(seconds=-5)
    )
    try:
        decode_access_token(token.token)
    except InvalidAccessToken:
        pass
    else:  # pragma: no cover
        raise AssertionError("Expired token was accepted.")


def test_tampered_access_token_is_rejected():
    import uuid

    token = create_access_token(user_id=uuid.uuid4(), role=Role.MANAGER, token_version=0)
    parts = token.token.split(".")
    tampered = ".".join([parts[0], parts[1], parts[2][:-2] + ("AA" if parts[2][-2:] != "AA" else "BB")])
    try:
        decode_access_token(tampered)
    except InvalidAccessToken:
        pass
    else:  # pragma: no cover
        raise AssertionError("Tampered token was accepted.")


def test_refresh_token_cannot_be_used_as_access_token(client):
    signup(client)
    login(client)
    raw_refresh = current_refresh_cookie(client)
    response = client.get("/api/account/me", headers=bearer(raw_refresh))
    assert response.status_code == 401


def test_refresh_token_hash_is_sha256_hex_not_raw():
    raw = "opaque-refresh-token-value"
    digest = hash_refresh_token(raw)
    assert digest != raw
    assert len(digest) == 64
    assert digest == hash_refresh_token(raw)


def test_roles_are_centralized_and_identical_in_template():
    assert PERMISSIONS[Role.ADMIN] == PERMISSIONS[Role.MANAGER]
    for role in Role:
        assert permissions_for(role)
        assert role_has_permission(role, "dashboard:view")
        assert role_has_permission(role, "account:read")
        assert role_has_permission(role, "account:change_password")
    assert permissions_for("unknown") == frozenset()
    assert not role_has_permission("unknown", "account:read")


def test_cookie_endpoints_reject_untrusted_origin(client):
    signup(client)
    assert login(client).status_code == 200
    response = client.post("/api/auth/refresh", headers={"Origin": "https://evil.example"})
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "ORIGIN_NOT_ALLOWED"
    # The original cookie is untouched by the rejected request.
    assert client.post("/api/auth/refresh").status_code == 200


def test_cors_allows_only_configured_origins_with_credentials(client):
    allowed = client.options(
        "/api/auth/login",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert allowed.headers["access-control-allow-credentials"] == "true"

    denied = client.options(
        "/api/auth/login",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert "access-control-allow-origin" not in denied.headers


def test_production_settings_require_secure_cookie_and_https_origins():
    base = {
        "app_env": "production",
        "secret_key": "a" * 64,
        "cookie_secure": True,
        "cookie_samesite": "lax",
        "frontend_origins": "https://app.example.com",
        "database_url": "postgresql+psycopg://user:pass@db:5432/app",
    }
    assert Settings(**base).is_production

    for override in (
        {"cookie_secure": False},
        {"frontend_origins": "http://app.example.com"},
        {"secret_key": "replace-with-a-long-random-secret-at-least-32-characters"},
        {"secret_key": "short"},
        {"cookie_secure": False, "cookie_samesite": "none"},
    ):
        try:
            Settings(**{**base, **override})
        except ValidationError:
            pass
        else:  # pragma: no cover
            raise AssertionError(f"Invalid production settings accepted: {override}")


def test_validation_errors_use_consistent_shape(client):
    response = client.post("/api/auth/signup", json={"email": "nope"})
    assert response.status_code == 422
    body = response.json()
    assert body["detail"]["code"] == "VALIDATION_ERROR"
    assert body["detail"]["message"] == "The supplied data is invalid."
    assert isinstance(body["detail"]["fields"], dict)
    assert {"email", "username", "password", "confirm_password"} <= set(body["detail"]["fields"])


def test_security_headers_are_present(client):
    response = client.get("/api/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["x-request-id"]
