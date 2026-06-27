"""Integration tests for /api/v1/permissions/* endpoints — real DB, mocked Redis."""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.permission import Permission
from app.models.user import User

PERMISSIONS = "/api/v1/permissions/"


def _grant_payload(user_id: str, resource: str = "document:1", action: str = "read") -> dict:
    return {"user_id": user_id, "resource": resource, "action": action}


# ── POST /permissions ──────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_grant_returns_201_and_permission_fields(
    client: AsyncClient, test_user: User, auth_headers: dict
) -> None:
    payload = _grant_payload(str(test_user.id), "invoice:1", "read")
    response = await client.post(PERMISSIONS, json=payload, headers=auth_headers)

    assert response.status_code == 201
    body = response.json()
    assert body["user_id"] == str(test_user.id)
    assert body["resource"] == "invoice:1"
    assert body["action"] == "read"
    assert "id" in body
    assert "created_at" in body


@pytest.mark.asyncio
async def test_grant_id_is_valid_uuid(
    client: AsyncClient, test_user: User, auth_headers: dict
) -> None:
    response = await client.post(
        PERMISSIONS, json=_grant_payload(str(test_user.id), "r:99"), headers=auth_headers
    )

    assert response.status_code == 201
    uuid.UUID(response.json()["id"])


@pytest.mark.asyncio
async def test_grant_idempotent_returns_same_id(
    client: AsyncClient, test_user: User, auth_headers: dict
) -> None:
    payload = _grant_payload(str(test_user.id), resource="idem:1", action="write")

    first = await client.post(PERMISSIONS, json=payload, headers=auth_headers)
    second = await client.post(PERMISSIONS, json=payload, headers=auth_headers)

    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["id"] == second.json()["id"]


@pytest.mark.asyncio
async def test_grant_unknown_user_returns_404(
    client: AsyncClient, auth_headers: dict
) -> None:
    payload = _grant_payload(str(uuid.uuid4()))
    response = await client.post(PERMISSIONS, json=payload, headers=auth_headers)

    assert response.status_code == 404
    assert response.json()["detail"] == "User not found"


@pytest.mark.asyncio
async def test_grant_invalid_action_returns_422(
    client: AsyncClient, test_user: User, auth_headers: dict
) -> None:
    payload = _grant_payload(str(test_user.id), action="superadmin")
    response = await client.post(PERMISSIONS, json=payload, headers=auth_headers)

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_grant_missing_user_id_returns_422(
    client: AsyncClient, auth_headers: dict
) -> None:
    response = await client.post(
        PERMISSIONS, json={"resource": "doc:1", "action": "read"}, headers=auth_headers
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_grant_without_token_returns_401(client: AsyncClient, test_user: User) -> None:
    response = await client.post(PERMISSIONS, json=_grant_payload(str(test_user.id)))
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_grant_all_valid_actions_succeed(
    client: AsyncClient, test_user: User, auth_headers: dict
) -> None:
    for action in ("read", "write", "admin"):
        resource = f"multi-action:{action}"
        response = await client.post(
            PERMISSIONS,
            json=_grant_payload(str(test_user.id), resource=resource, action=action),
            headers=auth_headers,
        )
        assert response.status_code == 201, f"Expected 201 for action={action}"


# ── DELETE /permissions/{permission_id} ────────────────────────────────────────

@pytest.mark.asyncio
async def test_revoke_returns_204(
    client: AsyncClient, test_user: User, auth_headers: dict, db: AsyncSession
) -> None:
    perm = Permission(
        id=uuid.uuid4(),
        user_id=test_user.id,
        resource="revoke-me:1",
        action="read",
    )
    db.add(perm)
    await db.commit()

    response = await client.delete(f"{PERMISSIONS}{perm.id}", headers=auth_headers)

    assert response.status_code == 204
    assert response.content == b""


@pytest.mark.asyncio
async def test_revoke_not_found_returns_404(
    client: AsyncClient, auth_headers: dict
) -> None:
    response = await client.delete(f"{PERMISSIONS}{uuid.uuid4()}", headers=auth_headers)

    assert response.status_code == 404
    assert response.json()["detail"] == "Permission not found"


@pytest.mark.asyncio
async def test_revoke_invalid_uuid_returns_422(
    client: AsyncClient, auth_headers: dict
) -> None:
    response = await client.delete(f"{PERMISSIONS}not-a-uuid", headers=auth_headers)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_revoke_without_token_returns_401(
    client: AsyncClient, test_user: User, db: AsyncSession
) -> None:
    perm = Permission(
        id=uuid.uuid4(), user_id=test_user.id, resource="no-auth:1", action="read"
    )
    db.add(perm)
    await db.commit()

    response = await client.delete(f"{PERMISSIONS}{perm.id}")
    assert response.status_code == 401


# ── GET /permissions ───────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_list_returns_200_and_paginated_shape(
    client: AsyncClient, test_user: User, auth_headers: dict, db: AsyncSession
) -> None:
    for i in range(2):
        db.add(Permission(
            id=uuid.uuid4(), user_id=test_user.id, resource=f"list-test:{i}", action="read"
        ))
    await db.commit()

    response = await client.get(PERMISSIONS, params={"user_id": str(test_user.id)}, headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert "items" in body
    assert "total" in body
    assert "page" in body
    assert "size" in body
    assert "pages" in body
    assert isinstance(body["items"], list)
    assert body["total"] >= 2


@pytest.mark.asyncio
async def test_list_empty_user_returns_zero_total(
    client: AsyncClient, second_user: User, auth_headers: dict
) -> None:
    response = await client.get(
        PERMISSIONS, params={"user_id": str(second_user.id)}, headers=auth_headers
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 0
    assert body["items"] == []


@pytest.mark.asyncio
async def test_list_pagination_size_and_page(
    client: AsyncClient, test_user: User, auth_headers: dict, db: AsyncSession
) -> None:
    for i in range(3):
        db.add(Permission(
            id=uuid.uuid4(), user_id=test_user.id, resource=f"page-me:{i}", action="write"
        ))
    await db.commit()

    response = await client.get(
        PERMISSIONS,
        params={"user_id": str(test_user.id), "page": 1, "size": 1},
        headers=auth_headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == 1
    assert body["size"] == 1
    assert body["page"] == 1
    assert body["pages"] >= 1


@pytest.mark.asyncio
async def test_list_size_exceeding_max_returns_422(
    client: AsyncClient, test_user: User, auth_headers: dict
) -> None:
    response = await client.get(
        PERMISSIONS,
        params={"user_id": str(test_user.id), "size": 101},
        headers=auth_headers,
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_list_unknown_user_returns_404(
    client: AsyncClient, auth_headers: dict
) -> None:
    response = await client.get(
        PERMISSIONS, params={"user_id": str(uuid.uuid4())}, headers=auth_headers
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "User not found"


@pytest.mark.asyncio
async def test_list_without_token_returns_401(client: AsyncClient, test_user: User) -> None:
    response = await client.get(PERMISSIONS, params={"user_id": str(test_user.id)})
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_list_missing_user_id_param_returns_422(
    client: AsyncClient, auth_headers: dict
) -> None:
    response = await client.get(PERMISSIONS, headers=auth_headers)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_list_items_never_expose_sensitive_fields(
    client: AsyncClient, test_user: User, auth_headers: dict, db: AsyncSession
) -> None:
    db.add(Permission(
        id=uuid.uuid4(), user_id=test_user.id, resource="sensitive:1", action="admin"
    ))
    await db.commit()

    response = await client.get(
        PERMISSIONS, params={"user_id": str(test_user.id)}, headers=auth_headers
    )

    assert response.status_code == 200
    for item in response.json()["items"]:
        assert "hashed_password" not in item
