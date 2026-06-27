"""E2E scenarios for permission management flows.

Each test is a complete journey. State carries across steps.
All assertions happen at every step — not just the final one.
"""

import uuid
from unittest.mock import AsyncMock

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.permission import Permission
from app.models.user import User

REGISTER = "/api/v1/auth/register"
LOGIN = "/api/v1/auth/login"
PERMISSIONS = "/api/v1/permissions/"


def _unique_email(tag: str = "perm") -> str:
    return f"{tag}-{uuid.uuid4().hex[:8]}@example.com"



# ── Scenario 1: Grant → list → revoke → list again ────────────────────────────

@pytest.mark.asyncio
async def test_permission_grant_list_revoke_and_list_again(
    client: AsyncClient, test_user: User, auth_headers: dict, db: AsyncSession
) -> None:
    """Full permission lifecycle: grant → confirm listed → revoke → confirm gone."""
    resource = f"invoice:{uuid.uuid4().hex[:6]}"

    # 1. Grant permission
    r = await client.post(
        PERMISSIONS,
        json={"user_id": str(test_user.id), "resource": resource, "action": "read"},
        headers=auth_headers,
    )
    assert r.status_code == 201
    perm_id = r.json()["id"]
    assert r.json()["resource"] == resource
    assert r.json()["action"] == "read"

    # 2. List — should contain the granted permission
    r = await client.get(
        PERMISSIONS, params={"user_id": str(test_user.id)}, headers=auth_headers
    )
    assert r.status_code == 200
    body = r.json()
    perm_ids = [p["id"] for p in body["items"]]
    assert perm_id in perm_ids

    resources_in_list = [p["resource"] for p in body["items"]]
    assert resource in resources_in_list

    # 3. Revoke
    r = await client.delete(f"{PERMISSIONS}{perm_id}", headers=auth_headers)
    assert r.status_code == 204

    # 4. List again — granted permission must be absent
    r = await client.get(
        PERMISSIONS, params={"user_id": str(test_user.id)}, headers=auth_headers
    )
    assert r.status_code == 200
    remaining_ids = [p["id"] for p in r.json()["items"]]
    assert perm_id not in remaining_ids


# ── Scenario 2: Idempotent grant returns same record ──────────────────────────

@pytest.mark.asyncio
async def test_idempotent_grant_returns_same_id_both_times(
    client: AsyncClient, test_user: User, auth_headers: dict
) -> None:
    """Granting the same (user_id, resource, action) twice must return the same id."""
    resource = f"contract:{uuid.uuid4().hex[:6]}"
    payload = {"user_id": str(test_user.id), "resource": resource, "action": "write"}

    # 1. First grant
    r1 = await client.post(PERMISSIONS, json=payload, headers=auth_headers)
    assert r1.status_code == 201
    first_id = r1.json()["id"]

    # 2. Second identical grant
    r2 = await client.post(PERMISSIONS, json=payload, headers=auth_headers)
    assert r2.status_code == 201
    second_id = r2.json()["id"]

    # 3. IDs must match
    assert first_id == second_id

    # 4. Only one record in the list
    r = await client.get(
        PERMISSIONS,
        params={"user_id": str(test_user.id)},
        headers=auth_headers,
    )
    matching = [p for p in r.json()["items"] if p["resource"] == resource]
    assert len(matching) == 1


# ── Scenario 3: Multiple permissions, pagination ──────────────────────────────

@pytest.mark.asyncio
async def test_permission_pagination_across_multiple_grants(
    client: AsyncClient, test_user: User, auth_headers: dict
) -> None:
    """Grant 3 unique permissions and verify pagination returns correct subsets."""
    tag = uuid.uuid4().hex[:6]
    resources = [f"page-resource:{tag}:{i}" for i in range(3)]

    # 1. Grant 3 permissions
    for resource in resources:
        r = await client.post(
            PERMISSIONS,
            json={"user_id": str(test_user.id), "resource": resource, "action": "admin"},
            headers=auth_headers,
        )
        assert r.status_code == 201

    # 2. List all (default size=20) — all 3 should appear
    r = await client.get(
        PERMISSIONS, params={"user_id": str(test_user.id)}, headers=auth_headers
    )
    assert r.status_code == 200
    all_resources = [p["resource"] for p in r.json()["items"]]
    for resource in resources:
        assert resource in all_resources

    # 3. List with size=1 — exactly 1 item returned
    r = await client.get(
        PERMISSIONS,
        params={"user_id": str(test_user.id), "size": 1, "page": 1},
        headers=auth_headers,
    )
    assert r.status_code == 200
    assert len(r.json()["items"]) == 1
    assert r.json()["total"] >= 3
    assert r.json()["pages"] >= 3


# ── Scenario 4: Revoke non-existent permission ────────────────────────────────

@pytest.mark.asyncio
async def test_revoke_nonexistent_permission_returns_404(
    client: AsyncClient, auth_headers: dict
) -> None:
    """Revoking a permission that was never granted returns 404."""
    random_id = uuid.uuid4()
    r = await client.delete(f"{PERMISSIONS}{random_id}", headers=auth_headers)

    assert r.status_code == 404
    assert r.json()["detail"] == "Permission not found"


# ── Scenario 5: Grant requires valid user ─────────────────────────────────────

@pytest.mark.asyncio
async def test_grant_for_nonexistent_user_returns_404(
    client: AsyncClient, auth_headers: dict
) -> None:
    """Granting a permission to a non-existent user_id returns 404 immediately."""
    payload = {
        "user_id": str(uuid.uuid4()),
        "resource": "any:resource",
        "action": "read",
    }
    r = await client.post(PERMISSIONS, json=payload, headers=auth_headers)

    assert r.status_code == 404
    assert r.json()["detail"] == "User not found"


# ── Scenario 6: Different users' permissions are isolated ─────────────────────

@pytest.mark.asyncio
async def test_permissions_are_isolated_per_user(
    client: AsyncClient,
    test_user: User,
    second_user: User,
    auth_headers: dict,
) -> None:
    """User A's permissions must not appear in User B's list."""
    resource = f"isolated:{uuid.uuid4().hex[:6]}"

    # Grant permission to test_user only
    r = await client.post(
        PERMISSIONS,
        json={"user_id": str(test_user.id), "resource": resource, "action": "read"},
        headers=auth_headers,
    )
    assert r.status_code == 201

    # second_user's list must not contain it
    r = await client.get(
        PERMISSIONS,
        params={"user_id": str(second_user.id)},
        headers=auth_headers,
    )
    assert r.status_code == 200
    second_resources = [p["resource"] for p in r.json()["items"]]
    assert resource not in second_resources


# ── Scenario 7: Listing unknown user returns 404 ──────────────────────────────

@pytest.mark.asyncio
async def test_list_permissions_for_unknown_user_returns_404(
    client: AsyncClient, auth_headers: dict
) -> None:
    """Listing permissions for a user_id that doesn't exist returns 404."""
    r = await client.get(
        PERMISSIONS, params={"user_id": str(uuid.uuid4())}, headers=auth_headers
    )
    assert r.status_code == 404
    assert r.json()["detail"] == "User not found"
