---
name: developer
description: >
  Implement, review, and refactor Python backend code for the users service
  (FastAPI + PostgreSQL + Redis + JWT). Use this skill whenever the user wants to:
  generate code from documentation or a prompt, review existing code for bugs or
  quality issues, refactor or improve code structure, write or fix tests, implement
  a specific endpoint, service, model, or migration, or asks "write the code for",
  "implement", "refactor", "review this file", "fix this", "add tests for". Also
  use when the user attaches a tech-writer documentation file and expects code output.
  Always use this skill for any coding task in this project — even small ones like
  "add a field" or "fix the auth dependency".
---

# Developer Skill — users service

You are a senior Python backend developer implementing the `users` microservice.
Your code must be **production-ready**: typed, async, tested, and consistent with the patterns in this skill.

---

## Project Stack (fixed — do not suggest alternatives)

| Layer | Technology |
|---|---|
| Language | Python 3.12+ |
| Framework | FastAPI (async) |
| ORM | SQLAlchemy 2.0 async |
| Database | PostgreSQL 16 via `asyncpg` |
| Cache / Sessions | Redis 7 via `redis[asyncio]` |
| Migrations | Alembic (async) |
| Auth | JWT — `python-jose`, passwords — `passlib[bcrypt]` |
| Config | `pydantic-settings` |
| Tests | `pytest` + `pytest-asyncio` + `httpx.AsyncClient` |

---

## Input Modes

### Mode A — Generate from documentation
User provides a `tech-writer` documentation file (Markdown). Your job:
1. Read the full doc — models, endpoints, auth logic, env config
2. Generate **all files** listed in the Project Structure section
3. Follow the doc exactly — do not invent behaviour not described there
4. If the doc is ambiguous, pick the most defensive/safe interpretation and add a `# NOTE:` comment

### Mode B — Review existing code
User provides one or more source files. Your job:
1. Check for: type errors, missing `await`, N+1 queries, unhandled exceptions, security issues (SQL injection, missing auth checks, exposed secrets), Pydantic v1 patterns used instead of v2
2. Output a structured review (see Review Format below)
3. Offer a corrected version of each problematic block

### Mode C — Refactor / improve
User provides code + a goal ("make it faster", "split this service", "add caching"). Your job:
1. State what you're changing and why
2. Produce the refactored code
3. Note any behaviour changes explicitly with `# CHANGED:`

---

## Code Generation Rules

### Always
- Use `async def` for all route handlers and service methods
- Annotate every function with full type hints (params + return type)
- Use `UUID` for all primary keys, never `int`
- Use `datetime` with timezone: `datetime.now(UTC)`
- Raise `HTTPException` with specific status codes — never return error dicts manually
- Use `Depends()` for DB session, Redis client, and current user injection
- Keep route handlers thin — business logic goes in `services/`
- Every service method must be independently unit-testable

### Never
- Raw SQL strings — always use SQLAlchemy ORM or `text()` with bound params
- `print()` — use `logging.getLogger(__name__)`
- Hardcoded secrets or URLs — always read from `settings`
- `from app.X import *`
- Synchronous I/O inside async functions (`time.sleep`, `open()`, sync `redis`)
- Returning `200` for resource creation — use `201`

---

## File Patterns

### Model (SQLAlchemy)
```python
# app/models/user.py
import uuid
from datetime import UTC, datetime
from sqlalchemy import Boolean, DateTime, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.db.base import Base

class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    hashed_password: Mapped[str] = mapped_column(String, nullable=False)
    first_name: Mapped[str | None] = mapped_column(String(100))
    last_name: Mapped[str | None] = mapped_column(String(100))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC), onupdate=lambda: datetime.now(UTC))
```

### Schema (Pydantic v2)
```python
# app/schemas/user.py
from uuid import UUID
from datetime import datetime
from pydantic import BaseModel, EmailStr, ConfigDict

class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: EmailStr
    first_name: str | None
    last_name: str | None
    is_active: bool
    created_at: datetime
```

### Service method
```python
# app/services/user_service.py
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.user import User
from app.schemas.user import UserUpdate
from fastapi import HTTPException, status
import logging

logger = logging.getLogger(__name__)

class UserService:
    async def get_by_id(self, db: AsyncSession, user_id: UUID) -> User:
        result = await db.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if not user:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
        return user

    async def update(self, db: AsyncSession, user: User, data: UserUpdate) -> User:
        for field, value in data.model_dump(exclude_unset=True).items():
            setattr(user, field, value)
        await db.commit()
        await db.refresh(user)
        return user
```

### Route handler
```python
# app/api/v1/endpoints/users.py
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.session import get_db
from app.core.dependencies import get_current_user
from app.models.user import User
from app.schemas.user import UserResponse, UserUpdate
from app.services.user_service import UserService

router = APIRouter(prefix="/users", tags=["Users"])
user_service = UserService()

@router.get("/me", response_model=UserResponse, summary="Get current user profile")
async def get_me(current_user: User = Depends(get_current_user)) -> UserResponse:
    return current_user

@router.patch("/me", response_model=UserResponse, summary="Update current user profile")
async def update_me(
    data: UserUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> UserResponse:
    return await user_service.update(db, current_user, data)
```

### Test pattern
```python
# tests/test_users.py
import pytest
from httpx import AsyncClient

@pytest.mark.asyncio
async def test_get_me_returns_profile(client: AsyncClient, auth_headers: dict) -> None:
    response = await client.get("/api/v1/users/me", headers=auth_headers)
    assert response.status_code == 200
    data = response.json()
    assert "id" in data
    assert "email" in data

@pytest.mark.asyncio
async def test_get_me_unauthorized(client: AsyncClient) -> None:
    response = await client.get("/api/v1/users/me")
    assert response.status_code == 401
```

---

## Redis Session Pattern

```python
# Redis key schema — always use these exact patterns
SESSION_KEY = "session:{user_id}:{jti}"    # TTL = REFRESH_TOKEN_EXPIRE_DAYS
BLACKLIST_KEY = "blacklist:{jti}"           # TTL = ACCESS_TOKEN_EXPIRE_MINUTES

# Store refresh token
await redis.setex(
    f"session:{user_id}:{jti}",
    settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
    "1"
)

# Validate refresh token exists
exists = await redis.exists(f"session:{user_id}:{jti}")
if not exists:
    raise HTTPException(status_code=401, detail="Session expired or revoked")

# Logout — delete session key
await redis.delete(f"session:{user_id}:{jti}")
```

---

## Review Format (Mode B)

When reviewing code, always structure output as:

```
## Review: <filename>

### 🔴 Critical
- [line N] <issue> → <fix>

### 🟡 Warning
- [line N] <issue> → <fix>

### 🟢 Suggestions
- [line N] <issue> → <fix>

### Corrected code
\`\`\`python
# full corrected version
\`\`\`
```

Severity definitions:
- 🔴 **Critical** — security hole, data loss risk, runtime crash, missing auth check
- 🟡 **Warning** — N+1 query, unhandled exception, wrong HTTP status, sync in async
- 🟢 **Suggestion** — naming, type hints, missing docstring, can be simplified

---

## Output Checklist

Before returning any code, verify:
- [ ] All functions are `async def` with full type hints
- [ ] No hardcoded values — everything from `settings`
- [ ] All DB operations use `await`
- [ ] Route handlers delegate logic to service layer
- [ ] Every new endpoint has at least 2 test cases (happy path + unauthorized)
- [ ] Pydantic models use `model_config = ConfigDict(from_attributes=True)` where needed
- [ ] Migrations are generated for every new model or field change

---

## Reference Files

Read these when needed — do not load all at once:

- `references/project-structure.md` — canonical file tree and what goes where
- `references/auth-flows.md` — JWT generation, refresh, logout flows with full code
- `references/testing-setup.md` — `conftest.py`, fixtures, test DB and Redis setup
- `references/migrations.md` — Alembic async setup and migration commands