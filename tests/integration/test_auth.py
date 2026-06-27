"""Integration tests for /api/v1/auth/* endpoints — real DB, mocked Redis."""

import uuid
from unittest.mock import AsyncMock

import pytest
from httpx import AsyncClient

from app.models.user import User

REGISTER = "/api/v1/auth/register"
LOGIN = "/api/v1/auth/login"
REFRESH = "/api/v1/auth/refresh"
LOGOUT = "/api/v1/auth/logout"


def _unique_email(prefix: str = "user") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"


# ── POST /register ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_register_returns_201_and_user_fields(client: AsyncClient) -> None:
    email = _unique_email("reg")
    response = await client.post(REGISTER, json={
        "email": email, "password": "securepass1", "first_name": "Ada", "last_name": "Lovelace",
    })

    assert response.status_code == 201
    body = response.json()
    assert body["email"] == email
    assert body["first_name"] == "Ada"
    assert body["last_name"] == "Lovelace"
    assert body["is_active"] is True
    assert "id" in body
    assert "created_at" in body


@pytest.mark.asyncio
async def test_register_never_exposes_hashed_password(client: AsyncClient) -> None:
    response = await client.post(REGISTER, json={
        "email": _unique_email(), "password": "securepass1",
    })

    assert response.status_code == 201
    body = response.json()
    assert "hashed_password" not in body
    assert "password" not in body


@pytest.mark.asyncio
async def test_register_id_is_valid_uuid(client: AsyncClient) -> None:
    response = await client.post(REGISTER, json={
        "email": _unique_email(), "password": "securepass1",
    })

    assert response.status_code == 201
    user_id = response.json()["id"]
    uuid.UUID(user_id)  # raises ValueError if not valid UUID


@pytest.mark.asyncio
async def test_register_duplicate_email_returns_409(client: AsyncClient) -> None:
    email = _unique_email("dup")
    await client.post(REGISTER, json={"email": email, "password": "pass12345"})

    response = await client.post(REGISTER, json={"email": email, "password": "pass12345"})

    assert response.status_code == 409
    assert response.json()["detail"] == "Email already exists"


@pytest.mark.asyncio
async def test_register_invalid_email_returns_422(client: AsyncClient) -> None:
    response = await client.post(REGISTER, json={"email": "not-an-email", "password": "pass12345"})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_register_missing_email_returns_422(client: AsyncClient) -> None:
    response = await client.post(REGISTER, json={"password": "pass12345"})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_register_missing_password_returns_422(client: AsyncClient) -> None:
    response = await client.post(REGISTER, json={"email": _unique_email()})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_register_short_password_returns_422(client: AsyncClient) -> None:
    response = await client.post(REGISTER, json={"email": _unique_email(), "password": "short"})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_register_optional_name_fields_default_to_null(client: AsyncClient) -> None:
    response = await client.post(REGISTER, json={"email": _unique_email(), "password": "pass12345"})

    assert response.status_code == 201
    body = response.json()
    assert body["first_name"] is None
    assert body["last_name"] is None


# ── POST /login ────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_login_returns_200_and_token_pair(
    client: AsyncClient, test_user: User, mock_redis: AsyncMock
) -> None:
    response = await client.post(LOGIN, json={
        "email": test_user.email, "password": "password123",
    })

    assert response.status_code == 200
    body = response.json()
    assert "access_token" in body
    assert "refresh_token" in body
    assert body["token_type"] == "bearer"


@pytest.mark.asyncio
async def test_login_wrong_password_returns_401(client: AsyncClient, test_user: User) -> None:
    response = await client.post(LOGIN, json={"email": test_user.email, "password": "wrongpass"})

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid credentials"


@pytest.mark.asyncio
async def test_login_unknown_email_returns_401(client: AsyncClient) -> None:
    response = await client.post(LOGIN, json={
        "email": "nobody@example.com", "password": "password123",
    })

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid credentials"


@pytest.mark.asyncio
async def test_login_missing_email_returns_422(client: AsyncClient) -> None:
    response = await client.post(LOGIN, json={"password": "password123"})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_login_missing_password_returns_422(client: AsyncClient) -> None:
    response = await client.post(LOGIN, json={"email": "x@y.com"})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_login_stores_session_key_in_redis(
    client: AsyncClient, test_user: User, mock_redis: AsyncMock
) -> None:
    mock_redis.setex.reset_mock()

    await client.post(LOGIN, json={"email": test_user.email, "password": "password123"})

    mock_redis.setex.assert_called_once()
    key = mock_redis.setex.call_args[0][0]
    assert key.startswith("session:")


@pytest.mark.asyncio
async def test_login_access_token_is_decodable_jwt(
    client: AsyncClient, test_user: User, mock_redis: AsyncMock
) -> None:
    from app.core.security import decode_token

    response = await client.post(LOGIN, json={"email": test_user.email, "password": "password123"})
    token = response.json()["access_token"]

    payload = decode_token(token)
    assert payload["type"] == "access"
    assert payload["sub"] == str(test_user.id)


# ── POST /refresh ──────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_refresh_returns_200_and_new_token_pair(
    client: AsyncClient, test_user: User, mock_redis: AsyncMock
) -> None:
    login = await client.post(LOGIN, json={"email": test_user.email, "password": "password123"})
    refresh_token = login.json()["refresh_token"]
    mock_redis.exists = AsyncMock(return_value=1)

    response = await client.post(REFRESH, json={"refresh_token": refresh_token})

    assert response.status_code == 200
    body = response.json()
    assert "access_token" in body
    assert "refresh_token" in body


@pytest.mark.asyncio
async def test_refresh_missing_session_returns_401(
    client: AsyncClient, test_user: User, mock_redis: AsyncMock
) -> None:
    login = await client.post(LOGIN, json={"email": test_user.email, "password": "password123"})
    refresh_token = login.json()["refresh_token"]
    mock_redis.exists = AsyncMock(return_value=0)

    response = await client.post(REFRESH, json={"refresh_token": refresh_token})

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_refresh_malformed_token_returns_401(client: AsyncClient) -> None:
    response = await client.post(REFRESH, json={"refresh_token": "not.a.real.token"})
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_refresh_access_token_type_returns_401(
    client: AsyncClient, test_user: User, mock_redis: AsyncMock
) -> None:
    login = await client.post(LOGIN, json={"email": test_user.email, "password": "password123"})
    access_token = login.json()["access_token"]  # wrong type

    response = await client.post(REFRESH, json={"refresh_token": access_token})

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_refresh_missing_field_returns_422(client: AsyncClient) -> None:
    response = await client.post(REFRESH, json={})
    assert response.status_code == 422


# ── POST /logout ───────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_logout_returns_204(
    client: AsyncClient, test_user: User, auth_headers: dict, mock_redis: AsyncMock
) -> None:
    login = await client.post(LOGIN, json={"email": test_user.email, "password": "password123"})
    refresh_token = login.json()["refresh_token"]

    response = await client.post(LOGOUT, json={"refresh_token": refresh_token}, headers=auth_headers)

    assert response.status_code == 204


@pytest.mark.asyncio
async def test_logout_without_auth_header_returns_401(client: AsyncClient) -> None:
    response = await client.post(LOGOUT, json={"refresh_token": "any_token"})
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_logout_missing_body_returns_422(
    client: AsyncClient, auth_headers: dict
) -> None:
    response = await client.post(LOGOUT, json={}, headers=auth_headers)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_logout_blacklists_access_token_in_redis(
    client: AsyncClient, test_user: User, auth_headers: dict, mock_redis: AsyncMock
) -> None:
    login = await client.post(LOGIN, json={"email": test_user.email, "password": "password123"})
    refresh_token = login.json()["refresh_token"]
    mock_redis.setex.reset_mock()

    await client.post(LOGOUT, json={"refresh_token": refresh_token}, headers=auth_headers)

    # setex is called to add the access token JTI to the blacklist
    assert mock_redis.setex.called
    key = mock_redis.setex.call_args[0][0]
    assert key.startswith("blacklist:")


@pytest.mark.asyncio
async def test_logout_deletes_refresh_session_from_redis(
    client: AsyncClient, test_user: User, auth_headers: dict, mock_redis: AsyncMock
) -> None:
    login = await client.post(LOGIN, json={"email": test_user.email, "password": "password123"})
    refresh_token = login.json()["refresh_token"]
    mock_redis.delete.reset_mock()

    await client.post(LOGOUT, json={"refresh_token": refresh_token}, headers=auth_headers)

    mock_redis.delete.assert_called()
