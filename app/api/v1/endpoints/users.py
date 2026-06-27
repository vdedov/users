from fastapi import APIRouter, Depends, Response, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user
from app.db.redis import get_redis
from app.db.session import get_db
from app.models.user import User
from app.schemas.user import ChangePasswordRequest, UpdateUserRequest, UserResponse
from app.services.auth_service import AuthService
from app.services.user_service import UserService

router = APIRouter()
user_service = UserService()
auth_service = AuthService()


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Get current user profile",
    responses={
        401: {"description": "Not authenticated", "content": {"application/json": {"example": {"detail": "Not authenticated"}}}},
    },
)
async def get_me(current_user: User = Depends(get_current_user)) -> UserResponse:
    return UserResponse.model_validate(current_user)


@router.patch(
    "/me",
    response_model=UserResponse,
    summary="Update current user profile",
    responses={
        400: {"description": "No fields to update", "content": {"application/json": {"example": {"detail": "No fields to update"}}}},
        401: {"description": "Not authenticated", "content": {"application/json": {"example": {"detail": "Not authenticated"}}}},
        409: {"description": "Email already taken", "content": {"application/json": {"example": {"detail": "Email already exists"}}}},
    },
)
async def update_me(
    data: UpdateUserRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> UserResponse:
    updated = await user_service.update(db, current_user, data)
    return UserResponse.model_validate(updated)


@router.post(
    "/me/change-password",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Change current user password",
    responses={
        400: {"description": "Wrong or unchanged password", "content": {"application/json": {"example": {"detail": "Current password is wrong"}}}},
        401: {"description": "Not authenticated", "content": {"application/json": {"example": {"detail": "Not authenticated"}}}},
    },
)
async def change_password(
    data: ChangePasswordRequest,
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
    current_user: User = Depends(get_current_user),
) -> Response:
    await user_service.change_password(db, current_user, data)
    await auth_service.invalidate_all_sessions(redis, str(current_user.id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
