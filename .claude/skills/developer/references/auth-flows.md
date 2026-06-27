# Auth Flows Reference

Full implementation reference for JWT + Redis session logic.

---

## `app/core/security.py`

```python
from datetime import UTC, datetime, timedelta
from uuid import uuid4
from jose import JWTError, jwt
from passlib.context import CryptContext
from app.core.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

def hash_password(password: str) -> str:
    return pwd_context.hash(password)

def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)

def create_access_token(user_id: str, email: str) -> str:
    expire = datetime.now(UTC) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {"sub": str(user_id), "email": email, "exp": expire, "type": "access"}
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)

def create_refresh_token(user_id: str) -> tuple[str, str]:
    """Returns (token, jti) — jti is used as Redis key component."""
    jti = str(uuid4())
    expire = datetime.now(UTC) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    payload = {"sub": str(user_id), "jti": jti, "exp": expire, "type": "refresh"}
    token = jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    return token, jti

def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    except JWTError:
        raise  # caller handles
```

---

## `app/core/dependencies.py`

```python
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.security import decode_token
from app.db.session import get_db
from app.models.user import User
from app.services.user_service import UserService

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")
user_service = UserService()

_401 = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
_403 = HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")

async def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    try:
        payload = decode_token(token)
        if payload.get("type") != "access":
            raise _401
        user_id: str = payload.get("sub")
        if not user_id:
            raise _401
    except JWTError:
        raise _401
    user = await user_service.get_by_id(db, user_id)
    if not user.is_active:
        raise _401
    return user

async def require_admin(current_user: User = Depends(get_current_user)) -> User:
    # Extend with actual role check when roles are added
    # For now, keep as a placeholder that passes through
    return current_user
```

---

## Auth Service — all four flows

```python
# app/services/auth_service.py
import logging
from uuid import UUID
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from redis.asyncio import Redis
from app.core.security import (
    hash_password, verify_password,
    create_access_token, create_refresh_token, decode_token,
)
from app.models.user import User
from app.schemas.auth import RegisterRequest, LoginRequest, TokenResponse
from app.services.user_service import UserService
from app.core.config import settings
from jose import JWTError

logger = logging.getLogger(__name__)
user_service = UserService()

SESSION_KEY = "session:{user_id}:{jti}"

class AuthService:

    # ── Register ──────────────────────────────────────────────────────────
    async def register(self, db: AsyncSession, data: RegisterRequest) -> User:
        existing = await user_service.get_by_email(db, data.email)
        if existing:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already exists")
        user = User(
            email=data.email,
            hashed_password=hash_password(data.password),
            first_name=data.first_name,
            last_name=data.last_name,
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return user

    # ── Login ─────────────────────────────────────────────────────────────
    async def login(self, db: AsyncSession, redis: Redis, data: LoginRequest) -> TokenResponse:
        user = await user_service.get_by_email(db, data.email)
        if not user or not verify_password(data.password, user.hashed_password):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
        if not user.is_active:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account is inactive")

        access_token = create_access_token(str(user.id), user.email)
        refresh_token, jti = create_refresh_token(str(user.id))

        await redis.setex(
            SESSION_KEY.format(user_id=user.id, jti=jti),
            settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
            "1",
        )
        return TokenResponse(access_token=access_token, refresh_token=refresh_token)

    # ── Refresh ───────────────────────────────────────────────────────────
    async def refresh(self, redis: Redis, refresh_token: str) -> TokenResponse:
        try:
            payload = decode_token(refresh_token)
            if payload.get("type") != "refresh":
                raise HTTPException(status_code=401, detail="Invalid token type")
            user_id = payload["sub"]
            jti = payload["jti"]
        except JWTError:
            raise HTTPException(status_code=401, detail="Invalid or expired refresh token")

        key = SESSION_KEY.format(user_id=user_id, jti=jti)
        if not await redis.exists(key):
            raise HTTPException(status_code=401, detail="Session expired or revoked")

        # Rotate: delete old session, issue new tokens
        await redis.delete(key)
        new_access = create_access_token(user_id, payload.get("email", ""))
        new_refresh, new_jti = create_refresh_token(user_id)
        await redis.setex(
            SESSION_KEY.format(user_id=user_id, jti=new_jti),
            settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
            "1",
        )
        return TokenResponse(access_token=new_access, refresh_token=new_refresh)

    # ── Logout ────────────────────────────────────────────────────────────
    async def logout(self, redis: Redis, refresh_token: str) -> None:
        try:
            payload = decode_token(refresh_token)
            user_id = payload["sub"]
            jti = payload["jti"]
        except JWTError:
            return  # already invalid — treat as success
        await redis.delete(SESSION_KEY.format(user_id=user_id, jti=jti))
```

---

## Token Response Schema

```python
# app/schemas/auth.py
from pydantic import BaseModel, EmailStr

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str
    first_name: str | None = None
    last_name: str | None = None

class LoginRequest(BaseModel):
    email: EmailStr
    password: str

class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"

class RefreshRequest(BaseModel):
    refresh_token: str
```
