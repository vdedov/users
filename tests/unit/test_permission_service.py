"""Unit tests for app/services/permission_service.py — all I/O mocked."""

import uuid
from datetime import UTC, datetime
from math import ceil
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.models.permission import Permission
from app.schemas.permission import PermissionAction, PermissionCreate
from app.services.permission_service import PermissionService

service = PermissionService()


def _make_permission(
    *,
    user_id: uuid.UUID | None = None,
    resource: str = "document:1",
    action: str = "read",
) -> Permission:
    return Permission(
        id=uuid.uuid4(),
        user_id=user_id or uuid.uuid4(),
        resource=resource,
        action=action,
        created_at=datetime.now(UTC),
    )


def _db_returning(obj) -> AsyncMock:
    mock_db = AsyncMock()
    mock_db.execute.return_value.scalar_one_or_none.return_value = obj
    return mock_db


def _db_for_list(count: int, items: list) -> AsyncMock:
    mock_db = AsyncMock()
    count_result = MagicMock()
    count_result.scalar_one.return_value = count
    items_result = MagicMock()
    items_result.scalars.return_value.all.return_value = items
    mock_db.execute = AsyncMock(side_effect=[count_result, items_result])
    return mock_db


# ── grant ─────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_grant_creates_new_permission_when_none_exists():
    db = _db_returning(None)
    user_id = uuid.uuid4()
    data = PermissionCreate(user_id=user_id, resource="doc:1", action=PermissionAction.read)

    result = await service.grant(db, data)

    db.add.assert_called_once()
    db.commit.assert_called_once()
    assert result.user_id == user_id
    assert result.resource == "doc:1"
    assert result.action == "read"


@pytest.mark.asyncio
async def test_grant_returns_existing_permission_when_duplicate():
    user_id = uuid.uuid4()
    existing = _make_permission(user_id=user_id, resource="doc:1", action="write")
    db = _db_returning(existing)

    data = PermissionCreate(user_id=user_id, resource="doc:1", action=PermissionAction.write)
    result = await service.grant(db, data)

    assert result is existing
    db.add.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.asyncio
async def test_grant_stores_action_as_string_value():
    db = _db_returning(None)
    data = PermissionCreate(user_id=uuid.uuid4(), resource="r:1", action=PermissionAction.admin)

    result = await service.grant(db, data)

    assert result.action == "admin"


# ── revoke ────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_revoke_deletes_existing_permission():
    perm = _make_permission()
    db = _db_returning(perm)

    await service.revoke(db, perm.id)

    db.delete.assert_called_once_with(perm)
    db.commit.assert_called_once()


@pytest.mark.asyncio
async def test_revoke_missing_permission_raises_404():
    db = _db_returning(None)

    with pytest.raises(HTTPException) as exc:
        await service.revoke(db, uuid.uuid4())

    assert exc.value.status_code == 404
    assert exc.value.detail == "Permission not found"
    db.delete.assert_not_called()


# ── list_for_user ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_list_for_user_returns_empty_response_when_no_permissions():
    user_id = uuid.uuid4()
    db = _db_for_list(count=0, items=[])

    result = await service.list_for_user(db, user_id, page=1, size=20)

    assert result.total == 0
    assert result.items == []
    assert result.page == 1
    assert result.pages == 1


@pytest.mark.asyncio
async def test_list_for_user_returns_correct_total():
    user_id = uuid.uuid4()
    perms = [_make_permission(user_id=user_id) for _ in range(3)]
    db = _db_for_list(count=3, items=perms)

    result = await service.list_for_user(db, user_id, page=1, size=20)

    assert result.total == 3
    assert len(result.items) == 3


@pytest.mark.asyncio
async def test_list_for_user_pagination_respects_size():
    user_id = uuid.uuid4()
    page_items = [_make_permission(user_id=user_id)]
    db = _db_for_list(count=5, items=page_items)

    result = await service.list_for_user(db, user_id, page=1, size=1)

    assert result.size == 1
    assert len(result.items) == 1


@pytest.mark.asyncio
async def test_list_for_user_calculates_pages_correctly():
    user_id = uuid.uuid4()
    db = _db_for_list(count=7, items=[])

    result = await service.list_for_user(db, user_id, page=1, size=3)

    assert result.pages == ceil(7 / 3)  # 3


@pytest.mark.asyncio
async def test_list_for_user_returns_page_number():
    user_id = uuid.uuid4()
    db = _db_for_list(count=10, items=[_make_permission(user_id=user_id)])

    result = await service.list_for_user(db, user_id, page=2, size=5)

    assert result.page == 2


@pytest.mark.asyncio
async def test_list_for_user_items_have_correct_fields():
    user_id = uuid.uuid4()
    perm = _make_permission(user_id=user_id, resource="invoice:99", action="admin")
    db = _db_for_list(count=1, items=[perm])

    result = await service.list_for_user(db, user_id, page=1, size=20)

    assert len(result.items) == 1
    item = result.items[0]
    assert str(item.user_id) == str(user_id)
    assert item.resource == "invoice:99"
    assert item.action == "admin"
