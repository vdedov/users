# Users Service — Technical Documentation

> **Stack:** Python 3.12 · FastAPI · PostgreSQL 16 · Redis 7 · JWT (HS256)
> **Version:** 1.0.0

---

## Table of Contents

1. [Service Overview](#1-service-overview)
2. [Project Structure](#2-project-structure)
3. [Data Models](#3-data-models)
4. [API Specification](#4-api-specification)
5. [Auth & Session Logic](#5-auth--session-logic)
6. [Environment Configuration](#6-environment-configuration)
7. [Setup & Run Instructions](#7-setup--run-instructions)
8. [Testing Strategy](#8-testing-strategy)
9. [Swagger / OpenAPI](#9-swagger--openapi)

---

## 1. Service Overview

The **Users Service** is a standalone RESTful microservice responsible for user identity and access management. It handles user registration, profile updates, JWT-based authentication with Redis-backed sessions, and fine-grained resource permission management.

```
┌─────────────────────────────────────────────────────────┐
│                      Client (HTTP)                       │
└───────────────────────────┬─────────────────────────────┘
                            │ REST / JSON
                            ▼
┌─────────────────────────────────────────────────────────┐
│               FastAPI Application (port 8000)            │
│  ┌──────────┐  ┌───────────┐  ┌───────────────────────┐ │
│  │   Auth   │  │   Users   │  │     Permissions        │ │
│  │  Router  │  │  Router   │  │       Router           │ │
│  └────┬─────┘  └─────┬─────┘  └──────────┬────────────┘ │
│       └──────────────┴──────────────────┬─┘             │
│                    Services Layer        │               │
└──────────────────────────┬──────────────┘               │
                           │                               │
          ┌────────────────┼────────────────┐             │
          ▼                ▼                ▼             │
┌──────────────┐  ┌──────────────┐  ┌──────────────┐    │
│ PostgreSQL 16│  │   Redis 7    │  │   Alembic    │    │
│  (users,     │  │  (sessions,  │  │ (migrations) │    │
│  permissions)│  │  blacklist)  │  └──────────────┘    │
└──────────────┘  └──────────────┘                      │
```

### Domain Model Summary

- **User** — core identity entity with credentials and profile fields.
- **Permission** — links a user to a named resource with an action (read/write/admin).
- Sessions are stateless on the app side: the access token is a signed JWT; refresh tokens are tracked in Redis.

---

## 2. Project Structure

```
users/
├── alembic/                        # Database migration environment
│   ├── versions/                   # Auto-generated migration scripts
│   ├── env.py                      # Alembic async engine configuration
│   └── script.py.mako              # Migration file template
├── app/
│   ├── api/
│   │   ├── __init__.py
│   │   └── v1/
│   │       ├── __init__.py
│   │       ├── router.py           # Aggregates all v1 routers
│   │       ├── auth.py             # /auth endpoints (register, login, refresh, logout)
│   │       ├── users.py            # /users endpoints (me, update, change-password)
│   │       └── permissions.py      # /permissions endpoints (grant, revoke, list)
│   ├── core/
│   │   ├── __init__.py
│   │   ├── config.py               # Pydantic Settings — reads from .env
│   │   ├── dependencies.py         # get_current_user, get_db, get_redis FastAPI deps
│   │   └── security.py             # JWT encode/decode, password hashing
│   ├── db/
│   │   ├── __init__.py
│   │   ├── base.py                 # SQLAlchemy declarative Base
│   │   ├── session.py              # Async engine + AsyncSessionLocal
│   │   └── redis.py                # Async Redis client factory
│   ├── models/
│   │   ├── __init__.py
│   │   ├── user.py                 # User ORM model
│   │   └── permission.py           # Permission ORM model
│   ├── schemas/
│   │   ├── __init__.py
│   │   ├── auth.py                 # RegisterRequest, LoginRequest, TokenResponse
│   │   ├── user.py                 # UserResponse, UpdateUserRequest, ChangePasswordRequest
│   │   └── permission.py           # PermissionRequest, PermissionResponse
│   ├── services/
│   │   ├── __init__.py
│   │   ├── user_service.py         # CRUD operations for User
│   │   ├── auth_service.py         # Token creation, refresh, logout logic
│   │   └── permission_service.py   # Grant/revoke/list permission logic
│   └── main.py                     # FastAPI app factory and startup configuration
├── tests/
│   ├── conftest.py                 # Fixtures: async client, test DB, Redis mock
│   ├── test_auth.py                # Tests for register, login, refresh, logout
│   ├── test_users.py               # Tests for profile read/update, password change
│   └── test_permissions.py         # Tests for grant, revoke, list permissions
├── .env.example                    # All required environment variables with comments
├── alembic.ini                     # Alembic configuration (points to async env.py)
├── docker-compose.yml              # App + PostgreSQL + Redis services
├── Dockerfile                      # Multi-stage production image
└── pyproject.toml                  # Project metadata and dependencies
```

---

## 3. Data Models

### User

```
User
├── id              UUID            PK, auto-generated (gen_random_uuid())
├── email           VARCHAR(255)    UNIQUE, NOT NULL, indexed
├── hashed_password VARCHAR(255)    NOT NULL
├── first_name      VARCHAR(100)    NULLABLE
├── last_name       VARCHAR(100)    NULLABLE
├── is_active       BOOLEAN         NOT NULL, DEFAULT true
├── created_at      TIMESTAMP(TZ)   NOT NULL, DEFAULT now()
└── updated_at      TIMESTAMP(TZ)   NOT NULL, DEFAULT now(), auto-updated on UPDATE
```

Indexes:
- `users_email_idx` — UNIQUE on `email`

### Permission

```
Permission
├── id              UUID            PK, auto-generated
├── user_id         UUID            NOT NULL, FK → users.id ON DELETE CASCADE, indexed
├── resource        VARCHAR(255)    NOT NULL   (e.g. "document:42", "report:7")
├── action          VARCHAR(50)     NOT NULL   (enum: "read" | "write" | "admin")
├── created_at      TIMESTAMP(TZ)   NOT NULL, DEFAULT now()
└── UNIQUE (user_id, resource, action)
```

Indexes:
- `permissions_user_id_idx` — on `user_id`
- `permissions_unique_idx` — UNIQUE on `(user_id, resource, action)`

### Action Enum

| Value | Meaning |
|-------|---------|
| `read` | Read-only access to the resource |
| `write` | Read + write access |
| `admin` | Full control including delegation |

---

## 4. API Specification

### Endpoint Summary

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/api/v1/auth/register` | No | Create a new user account |
| POST | `/api/v1/auth/login` | No | Authenticate and receive tokens |
| POST | `/api/v1/auth/refresh` | No (refresh token) | Issue new access token |
| POST | `/api/v1/auth/logout` | Yes | Invalidate current session |
| GET | `/api/v1/users/me` | Yes | Retrieve own profile |
| PATCH | `/api/v1/users/me` | Yes | Update own profile fields |
| POST | `/api/v1/users/me/change-password` | Yes | Change own password |
| POST | `/api/v1/permissions` | Yes | Grant a permission to a user |
| DELETE | `/api/v1/permissions/{permission_id}` | Yes | Revoke a permission |
| GET | `/api/v1/permissions` | Yes | List permissions for a user |

---

### Auth Endpoints

#### POST /api/v1/auth/register

```
Description: Register a new user account. Email must be globally unique.
Auth required: No
```

**Request body:**
```json
{
  "email": "jane.doe@example.com",
  "password": "S3cur3P@ssword!",
  "first_name": "Jane",
  "last_name": "Doe"
}
```

| Field | Type | Required | Constraints |
|-------|------|----------|-------------|
| `email` | string (EmailStr) | Yes | Valid email format, max 255 chars |
| `password` | string | Yes | Min 8 characters |
| `first_name` | string | No | Max 100 chars |
| `last_name` | string | No | Max 100 chars |

**Response 201 Created:**
```json
{
  "id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "email": "jane.doe@example.com",
  "first_name": "Jane",
  "last_name": "Doe",
  "is_active": true,
  "created_at": "2026-06-27T10:00:00Z"
}
```

**Error responses:**

| Code | Condition | Body |
|------|-----------|------|
| 409 | Email already registered | `{"detail": "Email already exists"}` |
| 422 | Validation error (e.g. invalid email format) | FastAPI default validation schema |
| 500 | Unexpected server error | `{"detail": "Internal server error"}` |

---

#### POST /api/v1/auth/login

```
Description: Authenticate with email and password. Returns access and refresh tokens.
Auth required: No
```

**Request body:**
```json
{
  "email": "jane.doe@example.com",
  "password": "S3cur3P@ssword!"
}
```

| Field | Type | Required |
|-------|------|----------|
| `email` | string (EmailStr) | Yes |
| `password` | string | Yes |

**Response 200 OK:**
```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIzZmE4NWY2NC01NzE3LTQ1NjItYjNmYy0yYzk2M2Y2NmFmYTYiLCJqdGkiOiJhYmMxMjMiLCJ0eXBlIjoiYWNjZXNzIiwiZXhwIjoxNzUxMDI0ODAwfQ.signature",
  "refresh_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIzZmE4NWY2NC01NzE3LTQ1NjItYjNmYy0yYzk2M2Y2NmFmYTYiLCJqdGkiOiJ4eXo3ODkiLCJ0eXBlIjoicmVmcmVzaCIsImV4cCI6MTc1MTYyNzIwMH0.signature",
  "token_type": "bearer"
}
```

**Error responses:**

| Code | Condition | Body |
|------|-----------|------|
| 401 | Invalid email or password | `{"detail": "Invalid credentials"}` |
| 403 | Account is deactivated | `{"detail": "Account is inactive"}` |
| 422 | Validation error | FastAPI default validation schema |
| 500 | Unexpected server error | `{"detail": "Internal server error"}` |

---

#### POST /api/v1/auth/refresh

```
Description: Exchange a valid refresh token for a new access token. The old refresh token
             is invalidated and a new one is issued (token rotation).
Auth required: No (refresh token in body)
```

**Request body:**
```json
{
  "refresh_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."
}
```

**Response 200 OK:**
```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "refresh_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "token_type": "bearer"
}
```

**Error responses:**

| Code | Condition | Body |
|------|-----------|------|
| 401 | Token expired, invalid signature, or already used | `{"detail": "Invalid or expired refresh token"}` |
| 422 | Missing body field | FastAPI default validation schema |
| 500 | Unexpected server error | `{"detail": "Internal server error"}` |

---

#### POST /api/v1/auth/logout

```
Description: Invalidate the current session. The access token's JTI is added to the
             Redis blacklist; the refresh token session key is deleted.
Auth required: Yes (Bearer JWT access token)
```

**Request body:**
```json
{
  "refresh_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."
}
```

**Response 204 No Content:** *(empty body)*

**Error responses:**

| Code | Condition | Body |
|------|-----------|------|
| 401 | Missing or expired access token | `{"detail": "Not authenticated"}` |
| 422 | Missing refresh_token field | FastAPI default validation schema |
| 500 | Unexpected server error | `{"detail": "Internal server error"}` |

---

### Users Endpoints

#### GET /api/v1/users/me

```
Description: Retrieve the authenticated user's profile.
Auth required: Yes (Bearer JWT access token)
```

**Request body:** *(none)*

**Response 200 OK:**
```json
{
  "id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "email": "jane.doe@example.com",
  "first_name": "Jane",
  "last_name": "Doe",
  "is_active": true,
  "created_at": "2026-06-27T10:00:00Z"
}
```

**Error responses:**

| Code | Condition | Body |
|------|-----------|------|
| 401 | Missing or expired access token | `{"detail": "Not authenticated"}` |
| 500 | Unexpected server error | `{"detail": "Internal server error"}` |

---

#### PATCH /api/v1/users/me

```
Description: Update the authenticated user's profile. Only the provided fields are changed;
             omitted fields remain unchanged.
Auth required: Yes (Bearer JWT access token)
```

**Request body (all fields optional, at least one must be present):**
```json
{
  "first_name": "Janet",
  "last_name": "Smith",
  "email": "janet.smith@example.com"
}
```

| Field | Type | Constraints |
|-------|------|-------------|
| `first_name` | string | Max 100 chars |
| `last_name` | string | Max 100 chars |
| `email` | string (EmailStr) | Valid email, unique, max 255 chars |

**Response 200 OK:**
```json
{
  "id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "email": "janet.smith@example.com",
  "first_name": "Janet",
  "last_name": "Smith",
  "is_active": true,
  "created_at": "2026-06-27T10:00:00Z"
}
```

**Error responses:**

| Code | Condition | Body |
|------|-----------|------|
| 400 | Request body is empty (no fields provided) | `{"detail": "No fields to update"}` |
| 401 | Missing or expired access token | `{"detail": "Not authenticated"}` |
| 409 | New email is already taken by another user | `{"detail": "Email already exists"}` |
| 422 | Validation error | FastAPI default validation schema |
| 500 | Unexpected server error | `{"detail": "Internal server error"}` |

---

#### POST /api/v1/users/me/change-password

```
Description: Change the authenticated user's password. Requires the current password
             for verification. All existing sessions are invalidated on success.
Auth required: Yes (Bearer JWT access token)
```

**Request body:**
```json
{
  "current_password": "S3cur3P@ssword!",
  "new_password": "N3wS3cur3P@ss!"
}
```

| Field | Type | Required | Constraints |
|-------|------|----------|-------------|
| `current_password` | string | Yes | Must match current stored hash |
| `new_password` | string | Yes | Min 8 characters, must differ from current |

**Response 204 No Content:** *(empty body)*

**Error responses:**

| Code | Condition | Body |
|------|-----------|------|
| 400 | `current_password` is incorrect | `{"detail": "Current password is wrong"}` |
| 400 | `new_password` is the same as the current password | `{"detail": "New password must differ from current"}` |
| 401 | Missing or expired access token | `{"detail": "Not authenticated"}` |
| 422 | Validation error (e.g. new_password too short) | FastAPI default validation schema |
| 500 | Unexpected server error | `{"detail": "Internal server error"}` |

---

### Permissions Endpoints

#### POST /api/v1/permissions

```
Description: Grant a named permission on a resource to a user. Idempotent: if the same
             (user_id, resource, action) tuple already exists, returns the existing record.
Auth required: Yes (Bearer JWT access token)
```

**Request body:**
```json
{
  "user_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "resource": "document:42",
  "action": "write"
}
```

| Field | Type | Required | Constraints |
|-------|------|----------|-------------|
| `user_id` | UUID | Yes | Must reference an existing active user |
| `resource` | string | Yes | Max 255 chars, any opaque identifier |
| `action` | string | Yes | One of: `read`, `write`, `admin` |

**Response 201 Created:**
```json
{
  "id": "7c9e6679-7425-40de-944b-e07fc1f90ae7",
  "user_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "resource": "document:42",
  "action": "write",
  "created_at": "2026-06-27T11:00:00Z"
}
```

**Error responses:**

| Code | Condition | Body |
|------|-----------|------|
| 401 | Missing or expired access token | `{"detail": "Not authenticated"}` |
| 404 | `user_id` does not match any user | `{"detail": "User not found"}` |
| 422 | Invalid action value or missing field | FastAPI default validation schema |
| 500 | Unexpected server error | `{"detail": "Internal server error"}` |

---

#### DELETE /api/v1/permissions/{permission_id}

```
Description: Revoke a specific permission by its ID.
Auth required: Yes (Bearer JWT access token)
```

**Path parameters:**

| Parameter | Type | Description |
|-----------|------|-------------|
| `permission_id` | UUID | The ID of the permission to revoke |

**Request body:** *(none)*

**Response 204 No Content:** *(empty body)*

**Error responses:**

| Code | Condition | Body |
|------|-----------|------|
| 401 | Missing or expired access token | `{"detail": "Not authenticated"}` |
| 404 | Permission with given ID does not exist | `{"detail": "Permission not found"}` |
| 422 | `permission_id` is not a valid UUID | FastAPI default validation schema |
| 500 | Unexpected server error | `{"detail": "Internal server error"}` |

---

#### GET /api/v1/permissions

```
Description: List all permissions for a given user. Supports pagination.
Auth required: Yes (Bearer JWT access token)
```

**Query parameters:**

| Parameter | Type | Required | Default | Description |
|-----------|------|----------|---------|-------------|
| `user_id` | UUID | Yes | — | Filter permissions belonging to this user |
| `page` | integer | No | 1 | Page number (1-based) |
| `size` | integer | No | 20 | Items per page (max 100) |

**Response 200 OK:**
```json
{
  "items": [
    {
      "id": "7c9e6679-7425-40de-944b-e07fc1f90ae7",
      "user_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
      "resource": "document:42",
      "action": "write",
      "created_at": "2026-06-27T11:00:00Z"
    },
    {
      "id": "1a2b3c4d-5e6f-7890-abcd-ef1234567890",
      "user_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
      "resource": "report:7",
      "action": "read",
      "created_at": "2026-06-27T11:05:00Z"
    }
  ],
  "total": 2,
  "page": 1,
  "size": 20,
  "pages": 1
}
```

**Error responses:**

| Code | Condition | Body |
|------|-----------|------|
| 401 | Missing or expired access token | `{"detail": "Not authenticated"}` |
| 404 | `user_id` does not match any user | `{"detail": "User not found"}` |
| 422 | `user_id` is not a valid UUID or `size` > 100 | FastAPI default validation schema |
| 500 | Unexpected server error | `{"detail": "Internal server error"}` |

---

## 5. Auth & Session Logic

### Token Types

| Type | Algorithm | Expiry | Signing key |
|------|-----------|--------|-------------|
| Access | HS256 | 15 minutes | `SECRET_KEY` |
| Refresh | HS256 | 7 days | `SECRET_KEY` |

### JWT Payload Fields

**Access token:**
```json
{
  "sub": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "jti": "unique-token-id-abc123",
  "type": "access",
  "exp": 1751024800,
  "iat": 1751023900
}
```

**Refresh token:**
```json
{
  "sub": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "jti": "unique-token-id-xyz789",
  "type": "refresh",
  "exp": 1751627200,
  "iat": 1751023900
}
```

| Field | Description |
|-------|-------------|
| `sub` | User UUID — the primary identity claim |
| `jti` | JWT ID — unique per token, used for blacklisting and session keying |
| `type` | `"access"` or `"refresh"` — validated before processing |
| `exp` | Unix timestamp of expiry |
| `iat` | Unix timestamp of issuance |

### Redis Key Schema

| Key pattern | TTL | Value | Purpose |
|-------------|-----|-------|---------|
| `session:{user_id}:{jti}` | 7 days | `"1"` | Marks a refresh token as valid; delete to revoke |
| `blacklist:{jti}` | 15 minutes | `"1"` | Prevents reuse of a revoked access token |

### Refresh Flow (Step by Step)

1. Client sends `POST /api/v1/auth/refresh` with the refresh token in the request body.
2. Server decodes the JWT — verifies signature and `exp`.
3. Server checks that `payload.type == "refresh"`. If not, return 401.
4. Server checks that `session:{user_id}:{jti}` exists in Redis. If missing, return 401 (token already used or revoked).
5. Server deletes `session:{user_id}:{jti}` from Redis (invalidate old refresh token — rotation).
6. Server generates a new access token (`jti_a`) and a new refresh token (`jti_r`).
7. Server writes `session:{user_id}:{jti_r}` to Redis with TTL 7 days.
8. Server returns the new `access_token` and `refresh_token`.

### Logout Flow (Step by Step)

1. Client sends `POST /api/v1/auth/logout` with Bearer access token in header and refresh token in body.
2. Server validates and decodes the access token; extracts `jti_a` and `user_id`.
3. Server writes `blacklist:{jti_a}` to Redis with TTL equal to the remaining lifetime of the access token.
4. Server decodes the refresh token (without verifying session — tolerates already-expired refresh tokens).
5. If `payload.type == "refresh"` and `session:{user_id}:{jti_r}` exists, server deletes it.
6. Server returns 204.

### Access Token Validation (per request)

Every protected endpoint runs `get_current_user` dependency:

1. Extract Bearer token from `Authorization` header.
2. Decode JWT — verify signature with `SECRET_KEY` and `exp`.
3. Confirm `payload.type == "access"`.
4. Check that `blacklist:{jti}` does **not** exist in Redis.
5. Load `User` by `payload.sub` from PostgreSQL.
6. Confirm `user.is_active == true`.
7. Return the `User` object to the route handler.

### Password Hashing

Library: `passlib[bcrypt]`
Algorithm: **bcrypt** with default cost factor (12 rounds).

```python
from passlib.context import CryptContext
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

hashed = pwd_context.hash("plaintext")
is_valid = pwd_context.verify("plaintext", hashed)
```

Plaintext passwords are **never** stored or logged.

---

## 6. Environment Configuration

```dotenv
# .env.example

# ── Database ───────────────────────────────────────────────────────────
# Full async DSN for PostgreSQL 16
# Format: postgresql+asyncpg://user:password@host:port/dbname
DATABASE_URL=postgresql+asyncpg://users_user:users_pass@localhost:5432/users_db

# ── Redis ──────────────────────────────────────────────────────────────
# Connection URL for Redis 7
# Format: redis://[:password@]host:port/db_number
REDIS_URL=redis://localhost:6379/0

# ── JWT ────────────────────────────────────────────────────────────────
# Random secret used to sign all tokens. Generate with:
#   python -c "import secrets; print(secrets.token_hex(32))"
# Required. Minimum 32 hex characters.
SECRET_KEY=changeme_generate_a_real_secret_before_running

# JWT signing algorithm. HS256 is the default and required value.
ALGORITHM=HS256

# Access token lifetime in minutes. Default: 15.
ACCESS_TOKEN_EXPIRE_MINUTES=15

# Refresh token lifetime in days. Default: 7.
REFRESH_TOKEN_EXPIRE_DAYS=7

# ── Application ────────────────────────────────────────────────────────
# Uvicorn bind address
HOST=0.0.0.0

# Uvicorn bind port
PORT=8000

# Set to "development" or "production". Controls debug mode and log level.
ENVIRONMENT=development
```

> **Required variables:** `DATABASE_URL`, `REDIS_URL`, `SECRET_KEY`.
> All others have safe defaults but should be reviewed before production.

---

## 7. Setup & Run Instructions

### Local (without Docker)

**Prerequisites:** Python 3.12, PostgreSQL 16 running, Redis 7 running.

```bash
# 1. Clone the repository
git clone https://github.com/your-org/users.git
cd users

# 2. Create and activate a virtual environment
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

# 3. Install dependencies (including dev extras)
pip install -e ".[dev]"

# 4. Configure environment variables
cp .env.example .env
# Edit .env: set DATABASE_URL, REDIS_URL, and SECRET_KEY

# 5. Create the database (if it doesn't exist yet)
createdb users_db                  # or via psql: CREATE DATABASE users_db;

# 6. Apply migrations
alembic upgrade head

# 7. Start the development server
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Swagger UI available at: `http://localhost:8000/docs`

### Docker

**Prerequisites:** Docker and Docker Compose (v2).

```bash
# 1. Clone the repository
git clone https://github.com/your-org/users.git
cd users

# 2. Copy and edit environment file
cp .env.example .env
# Set SECRET_KEY to a real value in .env

# 3. Build and start all services (app + postgres + redis)
docker compose up --build

# Expected output (last lines when healthy):
# users-app-1    | INFO:     Application startup complete.
# users-app-1    | INFO:     Uvicorn running on http://0.0.0.0:8000

# 4. Verify health
curl http://localhost:8000/health
# Expected: {"status": "ok"}
```

Swagger UI available at: `http://localhost:8000/docs`

To run in detached mode:
```bash
docker compose up --build -d
docker compose logs -f app     # stream logs
docker compose down            # stop and remove containers
```

### Migrations

**Apply all pending migrations:**
```bash
alembic upgrade head
```

**Create a new migration after changing a model:**
```bash
alembic revision --autogenerate -m "describe_what_changed"
# Review the generated file in alembic/versions/ before applying
alembic upgrade head
```

**Roll back the last migration:**
```bash
alembic downgrade -1
```

**Roll back to a specific revision:**
```bash
alembic history                        # list all revisions
alembic downgrade <revision_id>        # downgrade to that revision
```

**Run migrations inside Docker:**
```bash
docker compose exec app alembic upgrade head
```

---

## 8. Testing Strategy

### Test Stack

| Package | Version | Role |
|---------|---------|------|
| `pytest` | ≥8.0 | Test runner |
| `pytest-asyncio` | ≥0.23 | Async test support |
| `httpx` | ≥0.27 | Async HTTP client for endpoint testing |
| `pytest-mock` | ≥3.14 | Redis mock via `mocker.patch` |

### conftest.py Fixtures

| Fixture | Scope | Description |
|---------|-------|-------------|
| `async_client` | function | `AsyncClient` targeting the FastAPI app; uses a separate test database |
| `test_db` | session | Creates all tables before the test session; drops them after |
| `db_session` | function | Provides an `AsyncSession` connected to the test database; rolls back after each test |
| `redis_mock` | function | Patches `get_redis` with an in-memory `fakeredis.aioredis` instance |
| `registered_user` | function | Creates a user via `POST /register` and returns the response body |
| `auth_headers` | function | Calls login and returns `{"Authorization": "Bearer <access_token>"}` |

### Test Files

#### tests/test_auth.py

Covers: registration, login, token refresh, logout.

| # | Test case | Description |
|---|-----------|-------------|
| 1 | `test_register_success` | Valid payload → 201, user fields in response |
| 2 | `test_register_duplicate_email` | Same email twice → 409 |
| 3 | `test_register_invalid_email` | Malformed email → 422 |
| 4 | `test_register_short_password` | Password < 8 chars → 422 |
| 5 | `test_login_success` | Valid credentials → 200, both tokens present |
| 6 | `test_login_wrong_password` | Wrong password → 401 |
| 7 | `test_login_unknown_email` | Email not registered → 401 |
| 8 | `test_refresh_success` | Valid refresh token → 200, new token pair |
| 9 | `test_refresh_reuse_rejected` | Reuse refresh token after rotation → 401 |
| 10 | `test_refresh_expired_token` | Expired refresh token → 401 |
| 11 | `test_logout_success` | Valid access + refresh tokens → 204 |
| 12 | `test_logout_invalidates_access_token` | After logout, access token rejected → 401 |

#### tests/test_users.py

Covers: profile retrieval, profile update, password change.

| # | Test case | Description |
|---|-----------|-------------|
| 1 | `test_get_me_success` | Authenticated request → 200, correct fields |
| 2 | `test_get_me_unauthenticated` | No token → 401 |
| 3 | `test_update_me_partial` | Update only `first_name` → 200, other fields unchanged |
| 4 | `test_update_me_email` | Change email to available address → 200 |
| 5 | `test_update_me_duplicate_email` | Change email to taken address → 409 |
| 6 | `test_update_me_no_fields` | Empty body → 400 |
| 7 | `test_change_password_success` | Correct current password → 204 |
| 8 | `test_change_password_wrong_current` | Wrong current password → 400 |
| 9 | `test_change_password_same_password` | New = current → 400 |
| 10 | `test_change_password_invalidates_sessions` | Login with old password after change → 401 |

#### tests/test_permissions.py

Covers: grant, revoke, list permissions.

| # | Test case | Description |
|---|-----------|-------------|
| 1 | `test_grant_permission_success` | Valid payload → 201, permission fields in response |
| 2 | `test_grant_permission_idempotent` | Same payload twice → second call returns 201 with existing record |
| 3 | `test_grant_permission_invalid_action` | `action: "superadmin"` → 422 |
| 4 | `test_grant_permission_unknown_user` | Non-existent `user_id` → 404 |
| 5 | `test_revoke_permission_success` | Existing permission ID → 204 |
| 6 | `test_revoke_permission_not_found` | Random UUID → 404 |
| 7 | `test_list_permissions_success` | User with 2 permissions → 200, correct `total` and items |
| 8 | `test_list_permissions_empty` | User with no permissions → 200, `items: []`, `total: 0` |
| 9 | `test_list_permissions_pagination` | `size=1&page=2` on 3 permissions → 1 item, correct pagination fields |
| 10 | `test_list_permissions_unknown_user` | Non-existent `user_id` → 404 |

### Running Tests

**Locally:**
```bash
# Run all tests
pytest

# Run with verbose output
pytest -v

# Run a specific file
pytest tests/test_auth.py

# Run a specific test
pytest tests/test_auth.py::test_register_success

# Run with coverage report
pytest --cov=app --cov-report=term-missing
```

**In Docker:**
```bash
docker compose exec app pytest -v
```

> **Note:** Tests use a separate database defined by `TEST_DATABASE_URL` (defaults to `DATABASE_URL` with `_test` suffix). The test session creates tables via `Base.metadata.create_all()` and drops them on teardown — Alembic migrations are **not** used during testing.

---

## 9. Swagger / OpenAPI

### Accessing the Docs

| URL | Description |
|-----|-------------|
| `http://localhost:8000/docs` | Swagger UI (interactive) |
| `http://localhost:8000/redoc` | ReDoc (read-only) |
| `http://localhost:8000/openapi.json` | Raw OpenAPI 3.1 schema |

### Authenticating in Swagger UI

1. Call `POST /api/v1/auth/login` in Swagger UI with your credentials.
2. Copy the `access_token` value from the response.
3. Click the **Authorize** button (top right, lock icon).
4. In the `BearerAuth` field, paste the token value (without the `Bearer ` prefix — Swagger adds it automatically).
5. Click **Authorize** → **Close**.
6. All protected endpoints are now unlocked for the duration of the token's lifetime (15 minutes).

> `persistAuthorization: true` is set in `swagger_ui_parameters`, so the token survives page refreshes within the same browser tab.

### Tag Groups

Endpoints are organized into three sidebar groups:

| Tag | Endpoints |
|-----|-----------|
| **Auth** | `POST /register`, `POST /login`, `POST /refresh`, `POST /logout` |
| **Users** | `GET /me`, `PATCH /me`, `POST /me/change-password` |
| **Permissions** | `POST /permissions`, `DELETE /permissions/{id}`, `GET /permissions` |

### FastAPI App Configuration

```python
# app/main.py
from fastapi import FastAPI
from fastapi.security import OAuth2PasswordBearer

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")

app = FastAPI(
    title="Users Service",
    version="1.0.0",
    description="User identity and access management service.",
    swagger_ui_parameters={"persistAuthorization": True},
    openapi_tags=[
        {"name": "Auth", "description": "Registration, login, token refresh, logout"},
        {"name": "Users", "description": "Profile management and password changes"},
        {"name": "Permissions", "description": "Resource access control"},
    ],
)
```

### Health Check Endpoint

```
GET /health
Response 200: {"status": "ok"}
```

No authentication required. Used by Docker health checks and load balancers.
