"""Integration tests for /api/v1/users/* endpoints — real DB, mocked Redis."""

import uuid
from unittest.mock import AsyncMock

import pytest
from httpx import AsyncClient

from app.models.user import User

ME = "/api/v1/users/me"
CHANGE_PW = "/api/v1/users/me/change-password"


def _unique_email(prefix: str = "user") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"


# ── GET /users/me ──────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_get_me_returns_200_and_all_profile_fields(
    client: AsyncClient, test_user: User, auth_headers: dict
) -> None:
    response = await client.get(ME, headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == str(test_user.id)
    assert body["email"] == test_user.email
    assert body["first_name"] == test_user.first_name
    assert body["last_name"] == test_user.last_name
    assert body["is_active"] is True
    assert "created_at" in body


@pytest.mark.asyncio
async def test_get_me_never_exposes_hashed_password(
    client: AsyncClient, test_user: User, auth_headers: dict
) -> None:
    response = await client.get(ME, headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert "hashed_password" not in body
    assert "password" not in body


@pytest.mark.asyncio
async def test_get_me_without_token_returns_401(client: AsyncClient) -> None:
    response = await client.get(ME)
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_get_me_with_malformed_token_returns_401(client: AsyncClient) -> None:
    response = await client.get(ME, headers={"Authorization": "Bearer not.a.real.jwt"})
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_get_me_with_blacklisted_token_returns_401(
    client: AsyncClient, test_user: User, auth_headers: dict, mock_redis: AsyncMock
) -> None:
    # Simulate the access token's JTI being in the blacklist
    mock_redis.get = AsyncMock(return_value="1")

    response = await client.get(ME, headers=auth_headers)

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_get_me_id_is_valid_uuid(
    client: AsyncClient, test_user: User, auth_headers: dict
) -> None:
    response = await client.get(ME, headers=auth_headers)

    assert response.status_code == 200
    user_id = response.json()["id"]
    uuid.UUID(user_id)  # raises ValueError if not valid


# ── PATCH /users/me ────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_update_me_returns_200_and_changed_field(
    client: AsyncClient, test_user: User, auth_headers: dict
) -> None:
    response = await client.patch(ME, json={"first_name": "Updated"}, headers=auth_headers)

    assert response.status_code == 200
    assert response.json()["first_name"] == "Updated"


@pytest.mark.asyncio
async def test_update_me_partial_leaves_other_fields_unchanged(
    client: AsyncClient, test_user: User, auth_headers: dict
) -> None:
    original_email = test_user.email
    original_last = test_user.last_name

    response = await client.patch(ME, json={"first_name": "NewFirst"}, headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["first_name"] == "NewFirst"
    assert body["email"] == original_email
    assert body["last_name"] == original_last


@pytest.mark.asyncio
async def test_update_me_email_change_succeeds(
    client: AsyncClient, test_user: User, auth_headers: dict
) -> None:
    new_email = _unique_email("updated")

    response = await client.patch(ME, json={"email": new_email}, headers=auth_headers)

    assert response.status_code == 200
    assert response.json()["email"] == new_email


@pytest.mark.asyncio
async def test_update_me_duplicate_email_returns_409(
    client: AsyncClient, test_user: User, second_user: User, auth_headers: dict
) -> None:
    response = await client.patch(ME, json={"email": second_user.email}, headers=auth_headers)

    assert response.status_code == 409
    assert response.json()["detail"] == "Email already exists"


@pytest.mark.asyncio
async def test_update_me_empty_body_returns_400(
    client: AsyncClient, auth_headers: dict
) -> None:
    response = await client.patch(ME, json={}, headers=auth_headers)

    assert response.status_code == 400
    assert response.json()["detail"] == "No fields to update"


@pytest.mark.asyncio
async def test_update_me_without_token_returns_401(client: AsyncClient) -> None:
    response = await client.patch(ME, json={"first_name": "X"})
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_update_me_invalid_email_format_returns_422(
    client: AsyncClient, auth_headers: dict
) -> None:
    response = await client.patch(ME, json={"email": "not-an-email"}, headers=auth_headers)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_update_me_does_not_expose_hashed_password(
    client: AsyncClient, test_user: User, auth_headers: dict
) -> None:
    response = await client.patch(ME, json={"first_name": "X"}, headers=auth_headers)

    assert response.status_code == 200
    assert "hashed_password" not in response.json()


# ── POST /users/me/change-password ────────────────────────────────────────────

@pytest.mark.asyncio
async def test_change_password_returns_204(
    client: AsyncClient, test_user: User, auth_headers: dict, mock_redis: AsyncMock
) -> None:
    response = await client.post(
        CHANGE_PW,
        json={"current_password": "password123", "new_password": "NewPass456!"},
        headers=auth_headers,
    )

    assert response.status_code == 204
    assert response.content == b""


@pytest.mark.asyncio
async def test_change_password_wrong_current_returns_400(
    client: AsyncClient, test_user: User, auth_headers: dict
) -> None:
    response = await client.post(
        CHANGE_PW,
        json={"current_password": "wrongpassword", "new_password": "NewPass456!"},
        headers=auth_headers,
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Current password is wrong"


@pytest.mark.asyncio
async def test_change_password_same_value_returns_400(
    client: AsyncClient, test_user: User, auth_headers: dict
) -> None:
    response = await client.post(
        CHANGE_PW,
        json={"current_password": "password123", "new_password": "password123"},
        headers=auth_headers,
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "New password must differ from current"


@pytest.mark.asyncio
async def test_change_password_too_short_returns_422(
    client: AsyncClient, test_user: User, auth_headers: dict
) -> None:
    response = await client.post(
        CHANGE_PW,
        json={"current_password": "password123", "new_password": "short"},
        headers=auth_headers,
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_change_password_missing_fields_returns_422(
    client: AsyncClient, auth_headers: dict
) -> None:
    response = await client.post(CHANGE_PW, json={}, headers=auth_headers)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_change_password_without_token_returns_401(client: AsyncClient) -> None:
    response = await client.post(
        CHANGE_PW,
        json={"current_password": "password123", "new_password": "NewPass456!"},
    )
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_change_password_invalidates_sessions_via_redis(
    client: AsyncClient, test_user: User, auth_headers: dict, mock_redis: AsyncMock
) -> None:
    mock_redis.keys.reset_mock()

    await client.post(
        CHANGE_PW,
        json={"current_password": "password123", "new_password": "NewPass456!"},
        headers=auth_headers,
    )

    mock_redis.keys.assert_called_once()
    pattern_arg = mock_redis.keys.call_args[0][0]
    assert "session:" in pattern_arg
    assert str(test_user.id) in pattern_arg
