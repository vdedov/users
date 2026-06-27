# FastAPI Patterns Reference

Use this file when the service stack includes FastAPI, SQLAlchemy (async), or Redis sessions.

---

## Async SQLAlchemy Session

```python
# db/session.py
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

engine = create_async_engine(settings.DATABASE_URL, echo=False)
AsyncSessionLocal = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

async def get_db() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        yield session
```

Dependency injection pattern:
```python
@router.get("/me")
async def get_me(db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    ...
```

---

## JWT Middleware Pattern

```python
# core/dependencies.py
async def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db)
) -> User:
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        user_id: str = payload.get("sub")
        if user_id is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception
    user = await user_service.get_by_id(db, user_id)
    if user is None or not user.is_active:
        raise credentials_exception
    return user
```

---

## Redis Session Keys

| Key pattern | TTL | Purpose |
|---|---|---|
| `session:{user_id}:{jti}` | 7 days | Refresh token validity |
| `blacklist:{jti}` | 15 min | Revoked access tokens |

```python
# db/redis.py
import redis.asyncio as redis

async def get_redis() -> redis.Redis:
    client = redis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        yield client
    finally:
        await client.aclose()
```

---

## Swagger Bearer Auth Setup

```python
# main.py
from fastapi.security import OAuth2PasswordBearer

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")

app = FastAPI(
    title="Users Service",
    version="1.0.0",
    swagger_ui_parameters={"persistAuthorization": True},
)
```

In Swagger UI: click **Authorize** → paste `Bearer <access_token>` → all protected endpoints unlock.

---

## Alembic Async Config

```python
# alembic/env.py — key async snippet
from app.db.base import Base
from app.core.config import settings

target_metadata = Base.metadata

def run_migrations_online():
    connectable = create_async_engine(settings.DATABASE_URL)
    async def do_run():
        async with connectable.connect() as connection:
            await connection.run_sync(do_run_migrations)
    asyncio.run(do_run())
```

---

## pyproject.toml Dependencies

```toml
[project]
dependencies = [
  "fastapi>=0.111.0",
  "uvicorn[standard]>=0.29.0",
  "sqlalchemy[asyncio]>=2.0.0",
  "asyncpg>=0.29.0",
  "alembic>=1.13.0",
  "redis[asyncio]>=5.0.0",
  "python-jose[cryptography]>=3.3.0",
  "passlib[bcrypt]>=1.7.4",
  "pydantic-settings>=2.0.0",
]

[project.optional-dependencies]
dev = [
  "pytest>=8.0.0",
  "pytest-asyncio>=0.23.0",
  "httpx>=0.27.0",
  "pytest-mock>=3.14.0",
]
```
