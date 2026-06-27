# Integration Test Patterns Reference

Patterns for testing endpoints via `httpx.AsyncClient` with real test DB.

---

## Setting up DB state before a test

```python
# Directly insert via the db fixture — faster than going through the API
@pytest_asyncio.fixture
async def user_with_permission(db: AsyncSession, test_user):
    resource = Resource(name="reports", description="Report files")
    db.add(resource)
    await db.flush()

    perm = Permission(user_id=test_user.id, resource_id=resource.id, action="read")
    db.add(perm)
    await db.commit()
    await db.refresh(perm)
    return perm
```

---

## Asserting response shape (not just status)

Always verify the shape of the response body — not just the status code:

```python
@pytest.mark.asyncio
async def test_get_me_returns_correct_fields(client, auth_headers):
    response = await client.get("/api/v1/users/me", headers=auth_headers)
    assert response.status_code == 200

    body = response.json()
    # Required fields present
    assert "id" in body
    assert "email" in body
    assert "first_name" in body
    assert "last_name" in body
    assert "is_active" in body
    assert "created_at" in body

    # Sensitive fields absent
    assert "hashed_password" not in body
    assert "password" not in body
```

---

## Integration test matrix — Auth endpoints

```
POST /api/v1/auth/register
├── 201  valid payload                          → user fields, no hashed_password
├── 409  email already exists                   → {"detail": "Email already exists"}
├── 422  missing email field                    → FastAPI validation error
├── 422  invalid email format                   → FastAPI validation error
└── 422  missing password                       → FastAPI validation error

POST /api/v1/auth/login
├── 200  correct email + password               → access_token + refresh_token
├── 401  correct email, wrong password          → {"detail": "Invalid credentials"}
├── 401  unknown email                          → {"detail": "Invalid credentials"}
└── 422  missing fields                         → FastAPI validation error

POST /api/v1/auth/refresh
├── 200  valid refresh token, session in Redis  → new access_token + refresh_token
├── 401  valid JWT but session deleted (logout) → {"detail": "Session expired or revoked"}
├── 401  malformed token                        → {"detail": "..."}
└── 422  missing refresh_token field            → FastAPI validation error

POST /api/v1/auth/logout
├── 200  valid refresh token                    → redis.delete called
└── 200  invalid token                          → silent success (idempotent)
```

---

## Integration test matrix — Users endpoints

```
GET /api/v1/users/me
├── 200  valid token                            → profile fields
├── 401  no Authorization header               → {"detail": "Not authenticated"}
└── 401  expired/invalid token                 → {"detail": "Not authenticated"}

PATCH /api/v1/users/me
├── 200  valid token, valid fields             → updated fields reflected
├── 200  partial update (only first_name)      → other fields unchanged
├── 401  no token                              → 401
└── 422  invalid field type                    → 422

POST /api/v1/users/me/change-password
├── 200  correct old password                  → success
├── 400  wrong old password                    → {"detail": "..."}
├── 422  missing fields                        → 422
└── 401  no token                              → 401

GET /api/v1/users/{user_id}
├── 200  valid admin token, user exists        → user fields
├── 403  non-admin token                       → 403
├── 404  user does not exist                   → 404
└── 401  no token                              → 401
```

---

## Integration test matrix — Permissions endpoints

```
POST /api/v1/permissions
├── 201  valid grant                           → permission fields
├── 409  duplicate (same user+resource+action) → 409
├── 404  user_id does not exist               → 404
├── 404  resource_id does not exist           → 404
└── 401  no token                             → 401

GET /api/v1/permissions/{user_id}
├── 200  user has permissions                  → list of permissions
├── 200  user has no permissions               → empty list []
├── 404  user does not exist                  → 404
└── 401  no token                             → 401

DELETE /api/v1/permissions/{permission_id}
├── 204  permission exists                     → no body
├── 404  permission does not exist            → 404
└── 401  no token                             → 401
```

---

## Testing mock_redis interactions

```python
@pytest.mark.asyncio
async def test_login_stores_session_in_redis(client, mock_redis, db):
    await client.post("/api/v1/auth/register", json={
        "email": "redis@example.com", "password": "pass123456"
    })
    await client.post("/api/v1/auth/login", json={
        "email": "redis@example.com", "password": "pass123456"
    })
    # Verify Redis setex was called once (for the refresh token session)
    mock_redis.setex.assert_called_once()
    call_args = mock_redis.setex.call_args
    key = call_args[0][0]
    assert key.startswith("session:")

@pytest.mark.asyncio
async def test_logout_deletes_session_from_redis(client, mock_redis, auth_headers, test_user):
    # First login to get a refresh token
    login = await client.post("/api/v1/auth/login", json={
        "email": test_user.email, "password": "password123"
    })
    refresh_token = login.json()["refresh_token"]

    await client.post("/api/v1/auth/logout", json={"refresh_token": refresh_token})

    mock_redis.delete.assert_called_once()
```
