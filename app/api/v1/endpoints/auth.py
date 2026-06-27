from fastapi import APIRouter, Depends, Response, status
from fastapi.security import OAuth2PasswordBearer
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user, oauth2_scheme
from app.db.redis import get_redis
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import LoginRequest, LogoutRequest, RefreshRequest, RegisterRequest, TokenResponse
from app.schemas.user import UserResponse
from app.services.auth_service import AuthService

router = APIRouter()
auth_service = AuthService()


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user",
    responses={
        409: {"description": "Email already registered", "content": {"application/json": {"example": {"detail": "Email already exists"}}}},
        422: {"description": "Validation error"},
    },
)
async def register(
    data: RegisterRequest,
    db: AsyncSession = Depends(get_db),
) -> UserResponse:
    user = await auth_service.register(db, data)
    return UserResponse.model_validate(user)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Authenticate and receive tokens",
    responses={
        401: {"description": "Invalid credentials", "content": {"application/json": {"example": {"detail": "Invalid credentials"}}}},
        403: {"description": "Account deactivated", "content": {"application/json": {"example": {"detail": "Account is inactive"}}}},
    },
)
async def login(
    data: LoginRequest,
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
) -> TokenResponse:
    return await auth_service.login(db, redis, data)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Refresh access token",
    responses={
        401: {"description": "Invalid or expired refresh token", "content": {"application/json": {"example": {"detail": "Invalid or expired refresh token"}}}},
    },
)
async def refresh(
    data: RefreshRequest,
    redis: Redis = Depends(get_redis),
) -> TokenResponse:
    return await auth_service.refresh(redis, data.refresh_token)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Invalidate current session",
    responses={
        401: {"description": "Not authenticated", "content": {"application/json": {"example": {"detail": "Not authenticated"}}}},
    },
)
async def logout(
    data: LogoutRequest,
    token: str = Depends(oauth2_scheme),
    current_user: User = Depends(get_current_user),
    redis: Redis = Depends(get_redis),
) -> Response:
    await auth_service.logout(redis, token, data.refresh_token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
