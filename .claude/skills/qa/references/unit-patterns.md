# Unit Test Patterns Reference

Recipes for mocking every dependency in the `users` service.

---

## Mocking SQLAlchemy async session

```python
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

def make_db_returning(obj):
    """Returns a mock DB session whose .execute() yields obj via scalar_one_or_none."""
    mock_db = AsyncMock()
    mock_db.execute.return_value.scalar_one_or_none.return_value = obj
    return mock_db

def make_db_returning_list(items: list):
    """Returns a mock DB session whose .execute() yields a list via scalars().all()."""
    mock_db = AsyncMock()
    mock_db.execute.return_value.scalars.return_value.all.return_value = items
    return mock_db

def make_db_returning_none():
    return make_db_returning(None)
```

Usage:
```python
@pytest.mark.asyncio
async def test_service_raises_404_when_user_missing():
    db = make_db_returning_none()
    with pytest.raises(HTTPException) as exc:
        await user_service.get_by_id(db, uuid4())
    assert exc.value.status_code == 404
```

---

## Mocking Redis

```python
from unittest.mock import AsyncMock

def make_redis(*, exists=1, get=None):
    r = AsyncMock()
    r.exists = AsyncMock(return_value=exists)
    r.get = AsyncMock(return_value=get)
    r.setex = AsyncMock(return_value=True)
    r.delete = AsyncMock(return_value=1)
    return r
```

Usage:
```python
@pytest.mark.asyncio
async def test_refresh_fails_when_session_missing():
    redis = make_redis(exists=0)
    with pytest.raises(HTTPException) as exc:
        await auth_service.refresh(redis, valid_refresh_token)
    assert exc.value.status_code == 401
```

---

## Mocking `core/security.py` functions

```python
from unittest.mock import patch

# Mock token creation
with patch("app.services.auth_service.create_access_token", return_value="mocked.access.token"):
    result = await auth_service.login(db, redis, login_data)
    assert result.access_token == "mocked.access.token"

# Mock password verification
with patch("app.services.auth_service.verify_password", return_value=False):
    with pytest.raises(HTTPException) as exc:
        await auth_service.login(db, redis, login_data)
    assert exc.value.status_code == 401
```

---

## Testing `core/security.py` directly (no mocks needed)

```python
from app.core.security import hash_password, verify_password, create_access_token, decode_token

def test_hash_and_verify_password():
    hashed = hash_password("mypassword")
    assert verify_password("mypassword", hashed) is True
    assert verify_password("wrongpassword", hashed) is False

def test_access_token_payload():
    user_id = str(uuid4())
    token = create_access_token(user_id, "user@example.com")
    payload = decode_token(token)
    assert payload["sub"] == user_id
    assert payload["email"] == "user@example.com"
    assert payload["type"] == "access"

def test_decode_invalid_token_raises():
    from jose import JWTError
    with pytest.raises(JWTError):
        decode_token("not.a.valid.token")
```

---

## Unit test matrix for `auth_service.py`

| Method | Scenario | Mock setup | Expected |
|---|---|---|---|
| `register` | valid data | db returns None (no existing user) | User created, committed |
| `register` | duplicate email | db returns existing user | HTTPException 409 |
| `login` | correct creds | db returns user, verify_password=True | TokenResponse |
| `login` | wrong password | verify_password=False | HTTPException 401 |
| `login` | unknown email | db returns None | HTTPException 401 |
| `login` | inactive user | user.is_active=False | HTTPException 401 |
| `refresh` | valid session | redis.exists=1 | new TokenResponse |
| `refresh` | session missing | redis.exists=0 | HTTPException 401 |
| `refresh` | invalid JWT | decode raises JWTError | HTTPException 401 |
| `logout` | valid token | — | redis.delete called once |
| `logout` | invalid token | — | no exception (silent) |

## Unit test matrix for `user_service.py`

| Method | Scenario | Mock setup | Expected |
|---|---|---|---|
| `get_by_id` | user exists | db returns user | User returned |
| `get_by_id` | user missing | db returns None | HTTPException 404 |
| `get_by_email` | user exists | db returns user | User returned |
| `get_by_email` | user missing | db returns None | None returned |
| `update` | valid fields | — | updated fields reflected |
| `change_password` | correct old password | verify_password=True | password updated |
| `change_password` | wrong old password | verify_password=False | HTTPException 400 |
