"""Unit tests for app/services/user_service.py — all I/O mocked."""

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.core.security import hash_password, verify_password
from app.models.user import User
from app.schemas.user import ChangePasswordRequest, UpdateUserRequest
from app.services.user_service import UserService

service = UserService()


def _make_user(
    *,
    email: str = "user@example.com",
    password: str = "password123",
    first_name: str | None = "Test",
    last_name: str | None = "User",
    is_active: bool = True,
) -> User:
    return User(
        id=uuid.uuid4(),
        email=email,
        hashed_password=hash_password(password),
        first_name=first_name,
        last_name=last_name,
        is_active=is_active,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )


def _db_returning(obj) -> AsyncMock:
    mock_db = AsyncMock()
    mock_db.execute.return_value.scalar_one_or_none.return_value = obj
    return mock_db


# ── get_by_id ─────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_get_by_id_returns_user_when_found():
    user = _make_user()
    db = _db_returning(user)

    result = await service.get_by_id(db, user.id)

    assert result is user


@pytest.mark.asyncio
async def test_get_by_id_returns_none_when_missing():
    db = _db_returning(None)

    result = await service.get_by_id(db, uuid.uuid4())

    assert result is None


@pytest.mark.asyncio
async def test_get_by_id_accepts_string_uuid():
    user = _make_user()
    db = _db_returning(user)

    result = await service.get_by_id(db, str(user.id))

    assert result is user


# ── get_by_id_or_404 ──────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_get_by_id_or_404_returns_user_when_found():
    user = _make_user()
    db = _db_returning(user)

    result = await service.get_by_id_or_404(db, user.id)

    assert result is user


@pytest.mark.asyncio
async def test_get_by_id_or_404_raises_404_when_missing():
    db = _db_returning(None)

    with pytest.raises(HTTPException) as exc:
        await service.get_by_id_or_404(db, uuid.uuid4())

    assert exc.value.status_code == 404
    assert exc.value.detail == "User not found"


# ── get_by_email ──────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_get_by_email_returns_user_when_found():
    user = _make_user(email="found@example.com")
    db = _db_returning(user)

    result = await service.get_by_email(db, "found@example.com")

    assert result is user


@pytest.mark.asyncio
async def test_get_by_email_returns_none_when_missing():
    db = _db_returning(None)

    result = await service.get_by_email(db, "nobody@example.com")

    assert result is None


# ── update ────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_update_single_field_calls_commit():
    user = _make_user(first_name="Old")
    db = AsyncMock()

    data = UpdateUserRequest(first_name="New")
    result = await service.update(db, user, data)

    assert result.first_name == "New"
    db.commit.assert_called_once()
    db.refresh.assert_called_once()


@pytest.mark.asyncio
async def test_update_does_not_modify_unset_fields():
    user = _make_user(first_name="Keep", last_name="Also")
    db = AsyncMock()

    data = UpdateUserRequest(first_name="Changed")
    result = await service.update(db, user, data)

    assert result.first_name == "Changed"
    assert result.last_name == "Also"


@pytest.mark.asyncio
async def test_update_empty_request_raises_400():
    user = _make_user()
    db = AsyncMock()

    data = UpdateUserRequest()

    with pytest.raises(HTTPException) as exc:
        await service.update(db, user, data)

    assert exc.value.status_code == 400
    assert exc.value.detail == "No fields to update"
    db.commit.assert_not_called()


@pytest.mark.asyncio
async def test_update_new_email_with_no_conflict_succeeds():
    user = _make_user(email="old@example.com")
    db = _db_returning(None)  # get_by_email returns None (no duplicate)

    data = UpdateUserRequest(email="new@example.com")
    result = await service.update(db, user, data)

    assert result.email == "new@example.com"


@pytest.mark.asyncio
async def test_update_duplicate_email_raises_409():
    user = _make_user(email="mine@example.com")
    taken = _make_user(email="taken@example.com")
    db = _db_returning(taken)  # get_by_email finds existing user

    data = UpdateUserRequest(email="taken@example.com")

    with pytest.raises(HTTPException) as exc:
        await service.update(db, user, data)

    assert exc.value.status_code == 409
    assert exc.value.detail == "Email already exists"


@pytest.mark.asyncio
async def test_update_same_email_skips_duplicate_check():
    user = _make_user(email="same@example.com")
    db = AsyncMock()  # execute should NOT be called

    data = UpdateUserRequest(email="same@example.com")
    await service.update(db, user, data)

    # No DB execute call for duplicate check when email hasn't changed
    db.execute.assert_not_called()


# ── change_password ───────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_change_password_updates_hash_for_correct_current():
    user = _make_user(password="oldpass123")
    db = AsyncMock()

    data = ChangePasswordRequest(current_password="oldpass123", new_password="newpass456")
    await service.change_password(db, user, data)

    assert verify_password("newpass456", user.hashed_password)
    db.commit.assert_called_once()


@pytest.mark.asyncio
async def test_change_password_wrong_current_raises_400():
    user = _make_user(password="correctpass")
    db = AsyncMock()

    data = ChangePasswordRequest(current_password="wrongpass", new_password="newpass456")

    with pytest.raises(HTTPException) as exc:
        await service.change_password(db, user, data)

    assert exc.value.status_code == 400
    assert exc.value.detail == "Current password is wrong"
    db.commit.assert_not_called()


@pytest.mark.asyncio
async def test_change_password_same_value_raises_400():
    user = _make_user(password="samepass123")
    db = AsyncMock()

    data = ChangePasswordRequest(current_password="samepass123", new_password="samepass123")

    with pytest.raises(HTTPException) as exc:
        await service.change_password(db, user, data)

    assert exc.value.status_code == 400
    assert exc.value.detail == "New password must differ from current"
    db.commit.assert_not_called()
