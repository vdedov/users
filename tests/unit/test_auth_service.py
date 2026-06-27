"""Unit tests for app/services/auth_service.py — all I/O mocked."""

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, call

import pytest
from fastapi import HTTPException

from app.core.security import create_access_token, create_refresh_token, decode_token, hash_password
from app.models.user import User
from app.schemas.auth import LoginRequest, RegisterRequest
from app.services.auth_service import AuthService

service = AuthService()


def _make_user(
    *,
    email: str = "user@example.com",
    password: str = "password123",
    is_active: bool = True,
) -> User:
    return User(
        id=uuid.uuid4(),
        email=email,
        hashed_password=hash_password(password),
        is_active=is_active,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )


def _db_returning(obj) -> AsyncMock:
    mock_db = AsyncMock()
    mock_db.execute.return_value.scalar_one_or_none.return_value = obj
    return mock_db


def _make_redis(*, exists: int = 1) -> AsyncMock:
    r = AsyncMock()
    r.exists = AsyncMock(return_value=exists)
    r.setex = AsyncMock(return_value=True)
    r.delete = AsyncMock(return_value=1)
    r.get = AsyncMock(return_value=None)
    r.keys = AsyncMock(return_value=[])
    return r


# ── register ──────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_register_adds_and_commits_new_user():
    db = _db_returning(None)  # no existing user

    data = RegisterRequest(email="new@example.com", password="password123")
    user = await service.register(db, data)

    db.add.assert_called_once()
    db.commit.assert_called_once()
    assert user.email == "new@example.com"


@pytest.mark.asyncio
async def test_register_hashes_password_before_storing():
    db = _db_returning(None)

    data = RegisterRequest(email="new@example.com", password="plaintext")
    user = await service.register(db, data)

    assert user.hashed_password != "plaintext"
    assert user.hashed_password.startswith("$2b$")


@pytest.mark.asyncio
async def test_register_duplicate_email_raises_409():
    existing = _make_user(email="taken@example.com")
    db = _db_returning(existing)

    data = RegisterRequest(email="taken@example.com", password="password123")

    with pytest.raises(HTTPException) as exc:
        await service.register(db, data)

    assert exc.value.status_code == 409
    assert exc.value.detail == "Email already exists"
    db.add.assert_not_called()


@pytest.mark.asyncio
async def test_register_stores_optional_name_fields():
    db = _db_returning(None)

    data = RegisterRequest(
        email="name@example.com", password="password123",
        first_name="Jane", last_name="Doe",
    )
    user = await service.register(db, data)

    assert user.first_name == "Jane"
    assert user.last_name == "Doe"


# ── login ─────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_login_returns_token_response_for_valid_credentials():
    user = _make_user(password="password123")
    db = _db_returning(user)
    redis = _make_redis()

    data = LoginRequest(email=user.email, password="password123")
    result = await service.login(db, redis, data)

    assert result.access_token
    assert result.refresh_token
    assert result.token_type == "bearer"


@pytest.mark.asyncio
async def test_login_wrong_password_raises_401():
    user = _make_user(password="correctpass")
    db = _db_returning(user)
    redis = _make_redis()

    data = LoginRequest(email=user.email, password="wrongpass")

    with pytest.raises(HTTPException) as exc:
        await service.login(db, redis, data)

    assert exc.value.status_code == 401
    assert exc.value.detail == "Invalid credentials"


@pytest.mark.asyncio
async def test_login_unknown_email_raises_401():
    db = _db_returning(None)
    redis = _make_redis()

    data = LoginRequest(email="nobody@example.com", password="password123")

    with pytest.raises(HTTPException) as exc:
        await service.login(db, redis, data)

    assert exc.value.status_code == 401
    assert exc.value.detail == "Invalid credentials"


@pytest.mark.asyncio
async def test_login_inactive_user_raises_403():
    user = _make_user(password="password123", is_active=False)
    db = _db_returning(user)
    redis = _make_redis()

    data = LoginRequest(email=user.email, password="password123")

    with pytest.raises(HTTPException) as exc:
        await service.login(db, redis, data)

    assert exc.value.status_code == 403
    assert exc.value.detail == "Account is inactive"


@pytest.mark.asyncio
async def test_login_stores_refresh_session_in_redis():
    user = _make_user(password="password123")
    db = _db_returning(user)
    redis = _make_redis()

    data = LoginRequest(email=user.email, password="password123")
    await service.login(db, redis, data)

    redis.setex.assert_called_once()
    key = redis.setex.call_args[0][0]
    assert key.startswith(f"session:{user.id}:")


@pytest.mark.asyncio
async def test_login_access_token_payload_has_correct_sub():
    user = _make_user(password="password123")
    db = _db_returning(user)
    redis = _make_redis()

    data = LoginRequest(email=user.email, password="password123")
    result = await service.login(db, redis, data)

    payload = decode_token(result.access_token)
    assert payload["sub"] == str(user.id)


# ── refresh ───────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_refresh_returns_new_tokens_when_session_exists():
    user_id = str(uuid.uuid4())
    token, jti = create_refresh_token(user_id)
    redis = _make_redis(exists=1)

    result = await service.refresh(redis, token)

    assert result.access_token
    assert result.refresh_token


@pytest.mark.asyncio
async def test_refresh_deletes_old_session_key():
    user_id = str(uuid.uuid4())
    token, jti = create_refresh_token(user_id)
    redis = _make_redis(exists=1)

    await service.refresh(redis, token)

    redis.delete.assert_called_once_with(f"session:{user_id}:{jti}")


@pytest.mark.asyncio
async def test_refresh_stores_new_session_key():
    user_id = str(uuid.uuid4())
    token, _ = create_refresh_token(user_id)
    redis = _make_redis(exists=1)

    result = await service.refresh(redis, token)

    # setex called once to store new session
    redis.setex.assert_called_once()
    new_key = redis.setex.call_args[0][0]
    assert new_key.startswith(f"session:{user_id}:")


@pytest.mark.asyncio
async def test_refresh_missing_session_raises_401():
    user_id = str(uuid.uuid4())
    token, _ = create_refresh_token(user_id)
    redis = _make_redis(exists=0)

    with pytest.raises(HTTPException) as exc:
        await service.refresh(redis, token)

    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_refresh_invalid_jwt_raises_401():
    redis = _make_redis()

    with pytest.raises(HTTPException) as exc:
        await service.refresh(redis, "not.a.valid.jwt")

    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_refresh_access_token_type_raises_401():
    user_id = str(uuid.uuid4())
    access_token = create_access_token(user_id, "x@y.com")
    redis = _make_redis(exists=1)

    with pytest.raises(HTTPException) as exc:
        await service.refresh(redis, access_token)

    assert exc.value.status_code == 401


# ── logout ────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_logout_blacklists_access_token_jti():
    user_id = str(uuid.uuid4())
    access_token = create_access_token(user_id, "x@y.com")
    refresh_token, jti_r = create_refresh_token(user_id)
    redis = _make_redis()

    await service.logout(redis, access_token, refresh_token)

    # First setex call is for blacklist
    assert redis.setex.called
    blacklist_call = redis.setex.call_args_list[0]
    key = blacklist_call[0][0]
    assert key.startswith("blacklist:")


@pytest.mark.asyncio
async def test_logout_deletes_refresh_session_key():
    user_id = str(uuid.uuid4())
    access_token = create_access_token(user_id, "x@y.com")
    refresh_token, jti_r = create_refresh_token(user_id)
    redis = _make_redis()

    await service.logout(redis, access_token, refresh_token)

    redis.delete.assert_called_once_with(f"session:{user_id}:{jti_r}")


@pytest.mark.asyncio
async def test_logout_invalid_refresh_token_does_not_raise():
    user_id = str(uuid.uuid4())
    access_token = create_access_token(user_id, "x@y.com")
    redis = _make_redis()

    # Should complete silently, no exception
    await service.logout(redis, access_token, "totally.invalid.token")


@pytest.mark.asyncio
async def test_logout_invalid_access_token_does_not_raise():
    user_id = str(uuid.uuid4())
    refresh_token, _ = create_refresh_token(user_id)
    redis = _make_redis()

    await service.logout(redis, "bad.access.token", refresh_token)


# ── invalidate_all_sessions ───────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_invalidate_all_sessions_deletes_all_matching_keys():
    user_id = str(uuid.uuid4())
    keys = [f"session:{user_id}:jti1", f"session:{user_id}:jti2"]
    redis = _make_redis()
    redis.keys = AsyncMock(return_value=keys)

    await service.invalidate_all_sessions(redis, user_id)

    redis.keys.assert_called_once_with(f"session:{user_id}:*")
    redis.delete.assert_called_once_with(*keys)


@pytest.mark.asyncio
async def test_invalidate_all_sessions_no_keys_skips_delete():
    redis = _make_redis()
    redis.keys = AsyncMock(return_value=[])

    await service.invalidate_all_sessions(redis, str(uuid.uuid4()))

    redis.delete.assert_not_called()
