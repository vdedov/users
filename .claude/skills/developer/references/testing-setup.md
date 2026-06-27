# Testing Setup Reference

Full `conftest.py` and fixture reference for the `users` service test suite.

---

## `tests/conftest.py`

```python
import asyncio
from typing import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.session import get_db
from app.db.redis import get_redis
from app.main import app
from app.core.security import create_access_token, hash_password
from app.models.user import User

# ── Test database ──────────────────────────────────────────────────────────────
TEST_DATABASE_URL = "postgresql+asyncpg://test:test@localhost:5432/users_test"

test_engine = create_async_engine(TEST_DATABASE_URL, echo=False)
TestSessionLocal = sessionmaker(test_engine, class_=AsyncSession, expire_on_commit=False)

@pytest_asyncio.fixture(scope="session", autouse=True)
async def create_tables():
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)

@pytest_asyncio.fixture
async def db() -> AsyncGenerator[AsyncSession, None]:
    async with TestSessionLocal() as session:
        yield session
        await session.rollback()  # isolate each test

# ── Redis mock ─────────────────────────────────────────────────────────────────
@pytest.fixture
def mock_redis() -> AsyncMock:
    redis = AsyncMock()
    redis.exists = AsyncMock(return_value=1)
    redis.setex = AsyncMock(return_value=True)
    redis.delete = AsyncMock(return_value=1)
    redis.get = AsyncMock(return_value=None)
    return redis

# ── HTTP client ────────────────────────────────────────────────────────────────
@pytest_asyncio.fixture
async def client(db: AsyncSession, mock_redis: AsyncMock) -> AsyncGenerator[AsyncClient, None]:
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_redis] = lambda: mock_redis
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()

# ── Test user + auth headers ───────────────────────────────────────────────────
@pytest_asyncio.fixture
async def test_user(db: AsyncSession) -> User:
    user = User(
        email="test@example.com",
        hashed_password=hash_password("password123"),
        first_name="Test",
        last_name="User",
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user

@pytest.fixture
def auth_headers(test_user: User) -> dict:
    token = create_access_token(str(test_user.id), test_user.email)
    return {"Authorization": f"Bearer {token}"}

@pytest.fixture
def admin_headers(test_user: User) -> dict:
    # Extend when roles are added
    token = create_access_token(str(test_user.id), test_user.email)
    return {"Authorization": f"Bearer {token}"}
```

---

## `pytest.ini` / `pyproject.toml` test config

```toml
[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]
```

---

## Test patterns per domain

### Auth tests (`test_auth.py`)

| Test | Asserts |
|---|---|
| `test_register_success` | 201, returns user fields |
| `test_register_duplicate_email` | 409 |
| `test_register_invalid_email` | 422 |
| `test_login_success` | 200, returns access_token + refresh_token |
| `test_login_wrong_password` | 401 |
| `test_login_unknown_email` | 401 |
| `test_refresh_valid_token` | 200, returns new tokens |
| `test_refresh_invalid_token` | 401 |
| `test_refresh_revoked_session` | 401 (mock_redis.exists returns 0) |
| `test_logout_success` | 200, redis.delete called once |

### User tests (`test_users.py`)

| Test | Asserts |
|---|---|
| `test_get_me_success` | 200, returns profile fields |
| `test_get_me_no_token` | 401 |
| `test_get_me_invalid_token` | 401 |
| `test_update_me_success` | 200, updated fields reflected |
| `test_update_me_no_token` | 401 |
| `test_change_password_success` | 200 |
| `test_change_password_wrong_old` | 400 |

### Permission tests (`test_permissions.py`)

| Test | Asserts |
|---|---|
| `test_grant_permission_success` | 201 |
| `test_grant_duplicate_permission` | 409 |
| `test_list_permissions` | 200, list returned |
| `test_revoke_permission_success` | 204 |
| `test_revoke_nonexistent` | 404 |

---

## Docker test setup (`docker-compose.test.yml`)

```yaml
services:
  db_test:
    image: postgres:16-alpine
    environment:
      POSTGRES_USER: test
      POSTGRES_PASSWORD: test
      POSTGRES_DB: users_test

  redis_test:
    image: redis:7-alpine

  tests:
    build: .
    command: pytest -v --asyncio-mode=auto
    environment:
      DATABASE_URL: postgresql+asyncpg://test:test@db_test:5432/users_test
      REDIS_URL: redis://redis_test:6379/0
      SECRET_KEY: test-secret-key-32-characters-long
    depends_on:
      - db_test
      - redis_test
```

Run with:
```bash
docker compose -f docker-compose.test.yml run --rm tests
```
