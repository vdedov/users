import logging
from datetime import UTC, datetime

from fastapi import HTTPException, status
from jose import JWTError
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.models.user import User
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse
from app.services.user_service import UserService

logger = logging.getLogger(__name__)
user_service = UserService()

_SESSION_KEY = "session:{user_id}:{jti}"
_BLACKLIST_KEY = "blacklist:{jti}"


class AuthService:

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

    async def login(self, db: AsyncSession, redis: Redis, data: LoginRequest) -> TokenResponse:
        user = await user_service.get_by_email(db, data.email)
        if not user or not verify_password(data.password, user.hashed_password):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials"
            )
        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Account is inactive"
            )

        access_token = create_access_token(str(user.id), user.email)
        refresh_token, jti = create_refresh_token(str(user.id))

        await redis.setex(
            _SESSION_KEY.format(user_id=user.id, jti=jti),
            settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
            "1",
        )
        return TokenResponse(access_token=access_token, refresh_token=refresh_token)

    async def refresh(self, redis: Redis, refresh_token: str) -> TokenResponse:
        try:
            payload = decode_token(refresh_token)
        except JWTError:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired refresh token",
            )

        if payload.get("type") != "refresh":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired refresh token",
            )

        user_id: str = payload["sub"]
        jti: str = payload["jti"]
        session_key = _SESSION_KEY.format(user_id=user_id, jti=jti)

        if not await redis.exists(session_key):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired refresh token",
            )

        await redis.delete(session_key)

        new_access = create_access_token(user_id, "")
        new_refresh, new_jti = create_refresh_token(user_id)
        await redis.setex(
            _SESSION_KEY.format(user_id=user_id, jti=new_jti),
            settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
            "1",
        )
        return TokenResponse(access_token=new_access, refresh_token=new_refresh)

    async def logout(self, redis: Redis, access_token: str, refresh_token: str) -> None:
        try:
            access_payload = decode_token(access_token)
            jti_a: str | None = access_payload.get("jti")
            exp: int | None = access_payload.get("exp")
            if jti_a and exp:
                remaining = int(exp) - int(datetime.now(UTC).timestamp())
                if remaining > 0:
                    await redis.setex(_BLACKLIST_KEY.format(jti=jti_a), remaining, "1")
        except JWTError:
            pass

        try:
            refresh_payload = decode_token(refresh_token)
            if refresh_payload.get("type") == "refresh":
                user_id: str = refresh_payload["sub"]
                jti_r: str = refresh_payload["jti"]
                await redis.delete(_SESSION_KEY.format(user_id=user_id, jti=jti_r))
        except JWTError:
            pass

    async def invalidate_all_sessions(self, redis: Redis, user_id: str) -> None:
        pattern = f"session:{user_id}:*"
        keys = await redis.keys(pattern)
        if keys:
            await redis.delete(*keys)
