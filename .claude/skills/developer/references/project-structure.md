# Project Structure Reference

Canonical file tree for the `users` service. Every file listed here must exist.
Do not create files outside this structure without noting it explicitly.

```
users/
├── app/
│   ├── api/
│   │   └── v1/
│   │       ├── endpoints/
│   │       │   ├── __init__.py
│   │       │   ├── auth.py          # /auth — register, login, refresh, logout
│   │       │   ├── users.py         # /users — profile, update, change-password
│   │       │   └── permissions.py   # /permissions — grant, list, revoke
│   │       ├── __init__.py
│   │       └── router.py            # APIRouter aggregating all endpoint routers
│   ├── core/
│   │   ├── __init__.py
│   │   ├── config.py                # pydantic-settings Settings class
│   │   ├── security.py              # JWT encode/decode, password hash/verify
│   │   └── dependencies.py          # get_current_user, require_admin Depends
│   ├── db/
│   │   ├── __init__.py
│   │   ├── base.py                  # DeclarativeBase — import all models here
│   │   ├── session.py               # async engine, AsyncSessionLocal, get_db
│   │   └── redis.py                 # redis.asyncio client, get_redis
│   ├── models/
│   │   ├── __init__.py
│   │   ├── user.py                  # User ORM model
│   │   ├── resource.py              # Resource ORM model
│   │   └── permission.py            # Permission ORM model (user ↔ resource)
│   ├── schemas/
│   │   ├── __init__.py
│   │   ├── user.py                  # UserResponse, UserCreate, UserUpdate
│   │   ├── auth.py                  # LoginRequest, TokenResponse, RefreshRequest
│   │   └── permission.py            # PermissionCreate, PermissionResponse
│   ├── services/
│   │   ├── __init__.py
│   │   ├── user_service.py          # CRUD for User
│   │   ├── auth_service.py          # login, register, refresh, logout logic
│   │   └── permission_service.py    # grant, revoke, list permissions
│   └── main.py                      # FastAPI app init, router include, lifespan
├── alembic/
│   ├── versions/                    # auto-generated migration files
│   └── env.py                       # async Alembic env config
├── tests/
│   ├── __init__.py
│   ├── conftest.py                  # fixtures: client, db, redis mock, auth_headers
│   ├── test_auth.py                 # register, login, refresh, logout
│   ├── test_users.py                # get_me, update_me, change_password
│   └── test_permissions.py          # grant, list, revoke
├── .env.example
├── .env                             # gitignored
├── alembic.ini
├── docker-compose.yml               # app + postgres + redis
├── docker-compose.test.yml          # test runner + postgres + redis
├── Dockerfile
├── pyproject.toml
└── README.md
```

## Placement Rules

| What | Where |
|---|---|
| Business logic | `services/` |
| HTTP request/response parsing | `api/v1/endpoints/` |
| DB schema | `models/` |
| Input/output validation | `schemas/` |
| JWT, hashing | `core/security.py` |
| FastAPI `Depends` factories | `core/dependencies.py` |
| App settings | `core/config.py` |
| DB connection | `db/session.py` |
| Redis connection | `db/redis.py` |

## `app/db/base.py` — must import all models

```python
from sqlalchemy.orm import DeclarativeBase

class Base(DeclarativeBase):
    pass

# Import all models so Alembic can detect them
from app.models.user import User          # noqa: F401, E402
from app.models.resource import Resource  # noqa: F401, E402
from app.models.permission import Permission  # noqa: F401, E402
```

## `app/main.py` — lifespan + router setup

```python
from contextlib import asynccontextmanager
from fastapi import FastAPI
from app.api.v1.router import api_router
from app.core.config import settings

@asynccontextmanager
async def lifespan(app: FastAPI):
    # startup
    yield
    # shutdown

app = FastAPI(
    title="Users Service",
    version="1.0.0",
    lifespan=lifespan,
    swagger_ui_parameters={"persistAuthorization": True},
)

app.include_router(api_router, prefix="/api/v1")
```
