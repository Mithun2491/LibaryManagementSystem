from datetime import datetime, timedelta, timezone

from jose import jwt

from app.core.config import get_settings


def test_register_and_login_returns_valid_jwt(client):
    register = client.post(
        "/auth/register",
        json={"email": "new@example.com", "password": "secret123", "membership_category": "STUDENT"},
    )
    assert register.status_code == 201

    login = client.post("/auth/login", json={"email": "new@example.com", "password": "secret123"})
    assert login.status_code == 200
    body = login.json()
    payload = jwt.get_unverified_claims(body["access_token"])
    assert payload["type"] == "access"


def test_refresh_token_returns_new_access_token(client):
    client.post(
        "/auth/register",
        json={"email": "refresh@example.com", "password": "secret123", "membership_category": "STUDENT"},
    )
    login = client.post("/auth/login", json={"email": "refresh@example.com", "password": "secret123"})
    refresh_response = client.post("/auth/refresh", json={"refresh_token": login.json()["refresh_token"]})
    assert refresh_response.status_code == 200
    assert "access_token" in refresh_response.json()


def test_login_with_wrong_password_fails(client, member_user):
    response = client.post("/auth/login", json={"email": member_user.email, "password": "wrong"})
    assert response.status_code == 401


def test_invalid_token_rejected_on_protected_route(client):
    response = client.get("/auth/me", headers={"Authorization": "Bearer invalid"})
    assert response.status_code == 401


def test_expired_token_rejected_on_protected_route(client, member_user):
    settings = get_settings()
    expired_token = jwt.encode(
        {
            "sub": str(member_user.id),
            "type": "access",
            "iat": int(datetime.now(timezone.utc).timestamp()),
            "exp": int((datetime.now(timezone.utc) - timedelta(minutes=1)).timestamp()),
        },
        settings.secret_key,
        algorithm=settings.algorithm,
    )
    response = client.get("/auth/me", headers={"Authorization": f"Bearer {expired_token}"})
    assert response.status_code == 401


def test_member_cannot_access_admin_route(client, member_token):
    response = client.get("/admin/users", headers={"Authorization": f"Bearer {member_token}"})
    assert response.status_code == 403
