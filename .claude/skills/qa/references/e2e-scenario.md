# E2E Scenario Catalogue

Full end-to-end test scenarios for the `users` service.
Each scenario covers a complete user journey — multiple endpoints in sequence.

---

## Scenario 1 — Full auth lifecycle

```
register → login → get profile → update profile → refresh token → logout → verify token revoked
```

```python
@pytest.mark.asyncio
async def test_full_auth_lifecycle(client: AsyncClient):
    email, password = "lifecycle@example.com", "securepass123"

    # 1. Register
    r = await client.post("/api/v1/auth/register", json={"email": email, "password": password})
    assert r.status_code == 201
    user_id = r.json()["id"]

    # 2. Login
    r = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200
    access = r.json()["access_token"]
    refresh = r.json()["refresh_token"]
    headers = {"Authorization": f"Bearer {access}"}

    # 3. Get profile
    r = await client.get("/api/v1/users/me", headers=headers)
    assert r.status_code == 200
    assert r.json()["id"] == user_id

    # 4. Update profile
    r = await client.patch("/api/v1/users/me", headers=headers, json={"first_name": "Jane"})
    assert r.status_code == 200
    assert r.json()["first_name"] == "Jane"

    # 5. Refresh token
    r = await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh})
    assert r.status_code == 200
    new_refresh = r.json()["refresh_token"]

    # 6. Logout with new refresh token
    r = await client.post("/api/v1/auth/logout", json={"refresh_token": new_refresh})
    assert r.status_code == 200

    # 7. Old refresh token must be dead (mock_redis.exists returns 0 after delete)
    r = await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh})
    assert r.status_code == 401
```

---

## Scenario 2 — Password change invalidates old credentials

```
register → login → change password → try login with old password → login with new password
```

```python
@pytest.mark.asyncio
async def test_password_change_flow(client: AsyncClient):
    email = "pwchange@example.com"
    old_pw, new_pw = "oldpassword123", "newpassword456"

    # 1. Register + login
    await client.post("/api/v1/auth/register", json={"email": email, "password": old_pw})
    r = await client.post("/api/v1/auth/login", json={"email": email, "password": old_pw})
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}

    # 2. Change password
    r = await client.post("/api/v1/users/me/change-password", headers=headers, json={
        "old_password": old_pw,
        "new_password": new_pw,
    })
    assert r.status_code == 200

    # 3. Old password no longer works
    r = await client.post("/api/v1/auth/login", json={"email": email, "password": old_pw})
    assert r.status_code == 401

    # 4. New password works
    r = await client.post("/api/v1/auth/login", json={"email": email, "password": new_pw})
    assert r.status_code == 200
```

---

## Scenario 3 — Permission grant and revoke flow

```
register user → grant permission on resource → list permissions → revoke → list again (empty)
```

```python
@pytest.mark.asyncio
async def test_permission_grant_and_revoke(client: AsyncClient, auth_headers, test_user, db):
    from app.models.resource import Resource

    # Setup: create a resource directly in DB
    resource = Resource(name="invoices", description="Invoice files")
    db.add(resource)
    await db.commit()
    await db.refresh(resource)

    # 1. Grant permission
    r = await client.post("/api/v1/permissions", headers=auth_headers, json={
        "user_id": str(test_user.id),
        "resource_id": str(resource.id),
        "action": "read",
    })
    assert r.status_code == 201
    perm_id = r.json()["id"]

    # 2. List permissions — should have one
    r = await client.get(f"/api/v1/permissions/{test_user.id}", headers=auth_headers)
    assert r.status_code == 200
    perms = r.json()
    assert len(perms) == 1
    assert perms[0]["action"] == "read"

    # 3. Revoke permission
    r = await client.delete(f"/api/v1/permissions/{perm_id}", headers=auth_headers)
    assert r.status_code == 204

    # 4. List again — should be empty
    r = await client.get(f"/api/v1/permissions/{test_user.id}", headers=auth_headers)
    assert r.status_code == 200
    assert r.json() == []
```

---

## Scenario 4 — Duplicate permission is rejected

```
grant permission → grant same permission again → 409
```

```python
@pytest.mark.asyncio
async def test_duplicate_permission_returns_409(client: AsyncClient, auth_headers, test_user, db):
    from app.models.resource import Resource

    resource = Resource(name="contracts", description="Contract files")
    db.add(resource)
    await db.commit()
    await db.refresh(resource)

    payload = {
        "user_id": str(test_user.id),
        "resource_id": str(resource.id),
        "action": "write",
    }

    r1 = await client.post("/api/v1/permissions", headers=auth_headers, json=payload)
    assert r1.status_code == 201

    r2 = await client.post("/api/v1/permissions", headers=auth_headers, json=payload)
    assert r2.status_code == 409
```

---

## Scenario 5 — Token cannot be used after expiry (unit-level)

Test this at the unit level by manipulating the token payload directly:

```python
from datetime import UTC, datetime, timedelta
from jose import jwt
from app.core.config import settings

def make_expired_token(user_id: str) -> str:
    payload = {
        "sub": user_id,
        "email": "x@y.com",
        "exp": datetime.now(UTC) - timedelta(minutes=1),  # already expired
        "type": "access",
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)

@pytest.mark.asyncio
async def test_expired_access_token_returns_401(client: AsyncClient, test_user):
    token = make_expired_token(str(test_user.id))
    r = await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401
```

---

## E2E coverage map

| Scenario | Endpoints touched | Failure variant |
|---|---|---|
| Full auth lifecycle | register, login, get_me, patch_me, refresh, logout | revoked token → 401 |
| Password change | register, login, change-password, login | old password → 401 |
| Permission lifecycle | post permission, get permissions, delete permission | duplicate → 409 |
| Expired token | any protected endpoint | — |
| Inactive user | login | — |
