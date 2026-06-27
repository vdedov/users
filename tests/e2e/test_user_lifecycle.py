"""E2E scenarios for auth + user profile flows.

Each test is a complete journey through multiple endpoints. State carries across steps.
All assertions happen at every step — not just the final one.
"""

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from httpx import AsyncClient
from jose import jwt

from app.core.config import settings
from app.models.user import User

REGISTER = "/api/v1/auth/register"
LOGIN = "/api/v1/auth/login"
REFRESH = "/api/v1/auth/refresh"
LOGOUT = "/api/v1/auth/logout"
ME = "/api/v1/users/me"
CHANGE_PW = "/api/v1/users/me/change-password"


def _unique_email(tag: str = "e2e") -> str:
    return f"{tag}-{uuid.uuid4().hex[:8]}@example.com"


def _make_expired_access_token(user_id: str) -> str:
    payload = {
        "sub": user_id,
        "jti": str(uuid.uuid4()),
        "type": "access",
        "exp": datetime.now(UTC) - timedelta(minutes=1),
        "iat": datetime.now(UTC) - timedelta(minutes=16),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


# ── Scenario 1: Full auth lifecycle ───────────────────────────────────────────

@pytest.mark.asyncio
async def test_full_auth_lifecycle(client: AsyncClient, mock_redis: AsyncMock) -> None:
    """
    register → login → get profile → update profile → refresh token
    → logout → old refresh token rejected
    """
    email = _unique_email("lifecycle")
    password = "Lifecycle1!"

    # 1. Register
    r = await client.post(REGISTER, json={"email": email, "password": password, "first_name": "Alice"})
    assert r.status_code == 201
    user_id = r.json()["id"]
    assert r.json()["first_name"] == "Alice"
    assert "hashed_password" not in r.json()

    # 2. Login
    r = await client.post(LOGIN, json={"email": email, "password": password})
    assert r.status_code == 200
    tokens = r.json()
    assert "access_token" in tokens
    assert "refresh_token" in tokens
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    original_refresh = tokens["refresh_token"]

    # 3. Get profile
    r = await client.get(ME, headers=headers)
    assert r.status_code == 200
    assert r.json()["id"] == user_id
    assert r.json()["email"] == email
    assert r.json()["first_name"] == "Alice"

    # 4. Update profile
    r = await client.patch(ME, json={"first_name": "Updated Alice"}, headers=headers)
    assert r.status_code == 200
    assert r.json()["first_name"] == "Updated Alice"
    assert r.json()["email"] == email  # unchanged

    # 5. Refresh token (original_refresh → new tokens)
    # First call to redis.exists returns 1 (session active); second will return 0
    mock_redis.exists = AsyncMock(side_effect=[1, 0])
    r = await client.post(REFRESH, json={"refresh_token": original_refresh})
    assert r.status_code == 200
    new_tokens = r.json()
    assert "access_token" in new_tokens
    assert "refresh_token" in new_tokens
    new_refresh = new_tokens["refresh_token"]

    # 6. Logout with new refresh token
    new_headers = {"Authorization": f"Bearer {new_tokens['access_token']}"}
    r = await client.post(LOGOUT, json={"refresh_token": new_refresh}, headers=new_headers)
    assert r.status_code == 204

    # 7. Old refresh token must be rejected (session was rotated at step 5)
    r = await client.post(REFRESH, json={"refresh_token": original_refresh})
    assert r.status_code == 401


# ── Scenario 2: Password change flow ──────────────────────────────────────────

@pytest.mark.asyncio
async def test_password_change_invalidates_old_credentials(
    client: AsyncClient, mock_redis: AsyncMock
) -> None:
    """
    register → login → change password → old password login fails → new password login works
    """
    email = _unique_email("pwchange")
    old_pw = "OldPassword1!"
    new_pw = "NewPassword2!"

    # 1. Register + login
    r = await client.post(REGISTER, json={"email": email, "password": old_pw})
    assert r.status_code == 201

    r = await client.post(LOGIN, json={"email": email, "password": old_pw})
    assert r.status_code == 200
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}

    # 2. Change password
    r = await client.post(
        CHANGE_PW,
        json={"current_password": old_pw, "new_password": new_pw},
        headers=headers,
    )
    assert r.status_code == 204

    # 3. Old password must fail
    r = await client.post(LOGIN, json={"email": email, "password": old_pw})
    assert r.status_code == 401
    assert r.json()["detail"] == "Invalid credentials"

    # 4. New password must work
    r = await client.post(LOGIN, json={"email": email, "password": new_pw})
    assert r.status_code == 200
    assert "access_token" in r.json()


# ── Scenario 3: Expired access token rejected ─────────────────────────────────

@pytest.mark.asyncio
async def test_expired_access_token_rejected_on_any_protected_endpoint(
    client: AsyncClient, test_user: User
) -> None:
    """A manually crafted expired JWT must be rejected with 401."""
    expired_token = _make_expired_access_token(str(test_user.id))
    headers = {"Authorization": f"Bearer {expired_token}"}

    r = await client.get(ME, headers=headers)
    assert r.status_code == 401


# ── Scenario 4: Blacklisted token rejected after logout ───────────────────────

@pytest.mark.asyncio
async def test_blacklisted_access_token_rejected_after_logout(
    client: AsyncClient, mock_redis: AsyncMock
) -> None:
    """
    register → login → logout → same access token rejected on GET /me
    """
    email = _unique_email("blacklist")
    password = "Blacklist1!"

    # 1. Register + login
    r = await client.post(REGISTER, json={"email": email, "password": password})
    assert r.status_code == 201

    r = await client.post(LOGIN, json={"email": email, "password": password})
    assert r.status_code == 200
    access_token = r.json()["access_token"]
    refresh_token = r.json()["refresh_token"]
    headers = {"Authorization": f"Bearer {access_token}"}

    # 2. Access works before logout
    r = await client.get(ME, headers=headers)
    assert r.status_code == 200

    # 3. Logout
    r = await client.post(LOGOUT, json={"refresh_token": refresh_token}, headers=headers)
    assert r.status_code == 204

    # 4. Simulate blacklist: Redis now returns "1" for any blacklist key
    mock_redis.get = AsyncMock(return_value="1")

    # 5. Same access token must now be rejected
    r = await client.get(ME, headers=headers)
    assert r.status_code == 401


# ── Scenario 5: Profile update preserves unmodified fields ────────────────────

@pytest.mark.asyncio
async def test_partial_profile_update_preserves_all_other_fields(
    client: AsyncClient, mock_redis: AsyncMock
) -> None:
    """Only the supplied field changes; all others remain as registered."""
    email = _unique_email("partial")
    password = "Partial1!"

    r = await client.post(REGISTER, json={
        "email": email, "password": password,
        "first_name": "Original", "last_name": "Last",
    })
    assert r.status_code == 201

    r = await client.post(LOGIN, json={"email": email, "password": password})
    assert r.status_code == 200
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}

    # Update only last_name
    r = await client.patch(ME, json={"last_name": "Changed"}, headers=headers)
    assert r.status_code == 200

    body = r.json()
    assert body["first_name"] == "Original"    # unchanged
    assert body["last_name"] == "Changed"       # updated
    assert body["email"] == email               # unchanged
    assert body["is_active"] is True            # unchanged


# ── Scenario 6: Wrong current password blocks password change ─────────────────

@pytest.mark.asyncio
async def test_wrong_current_password_blocks_change(
    client: AsyncClient, test_user: User, auth_headers: dict
) -> None:
    """Wrong current_password at every step — the real password remains intact."""
    # Attempt 1: wrong current
    r = await client.post(
        CHANGE_PW,
        json={"current_password": "notmypassword", "new_password": "SomethingNew1!"},
        headers=auth_headers,
    )
    assert r.status_code == 400
    assert r.json()["detail"] == "Current password is wrong"

    # Real password still works for login
    r = await client.post(LOGIN, json={"email": test_user.email, "password": "password123"})
    assert r.status_code == 200
