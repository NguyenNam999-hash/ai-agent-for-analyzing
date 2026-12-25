from typing import Any

STRONG_PASSWORD = "StrongPassword123!"
NEW_PASSWORD = "BrandNewPassword456!"


def signup_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "email": "user@example.com",
        "username": "example_user",
        "password": STRONG_PASSWORD,
        "confirm_password": STRONG_PASSWORD,
    }
    payload.update(overrides)
    return payload


def login_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {"email": "user@example.com", "password": STRONG_PASSWORD}
    payload.update(overrides)
    return payload


def signup(client, **overrides):
    return client.post("/api/auth/signup", json=signup_payload(**overrides))


def login(client, **overrides):
    return client.post("/api/auth/login", json=login_payload(**overrides))


def signup_and_login(client, **overrides):
    created = signup(client, **overrides)
    assert created.status_code == 201, created.text
    response = login(client, email=overrides.get("email", "user@example.com"), password=overrides.get("password", STRONG_PASSWORD))
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def refresh_with_raw_token(client, raw_token: str):
    """Send an explicit refresh cookie, bypassing the client's cookie jar."""
    client.cookies.clear()
    return client.post("/api/auth/refresh", headers={"Cookie": f"refresh_token={raw_token}"})


def current_refresh_cookie(client) -> str | None:
    for cookie in client.cookies.jar:
        if cookie.name == "refresh_token":
            return cookie.value
    return None
