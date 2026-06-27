import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.permission import PermissionCreate, PermissionResponse, PaginatedPermissionResponse
from app.services.permission_service import PermissionService
from app.services.user_service import UserService

router = APIRouter()
permission_service = PermissionService()
user_service = UserService()


@router.post(
    "/",
    response_model=PermissionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Grant a permission to a user",
    responses={
        401: {"description": "Not authenticated", "content": {"application/json": {"example": {"detail": "Not authenticated"}}}},
        404: {"description": "User not found", "content": {"application/json": {"example": {"detail": "User not found"}}}},
        422: {"description": "Invalid action or missing field"},
    },
)
async def grant_permission(
    data: PermissionCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PermissionResponse:
    await user_service.get_by_id_or_404(db, data.user_id)
    perm = await permission_service.grant(db, data)
    return PermissionResponse.model_validate(perm)


@router.delete(
    "/{permission_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke a permission",
    responses={
        401: {"description": "Not authenticated", "content": {"application/json": {"example": {"detail": "Not authenticated"}}}},
        404: {"description": "Permission not found", "content": {"application/json": {"example": {"detail": "Permission not found"}}}},
    },
)
async def revoke_permission(
    permission_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    await permission_service.revoke(db, permission_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/",
    response_model=PaginatedPermissionResponse,
    summary="List permissions for a user",
    responses={
        401: {"description": "Not authenticated", "content": {"application/json": {"example": {"detail": "Not authenticated"}}}},
        404: {"description": "User not found", "content": {"application/json": {"example": {"detail": "User not found"}}}},
    },
)
async def list_permissions(
    user_id: uuid.UUID,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PaginatedPermissionResponse:
    await user_service.get_by_id_or_404(db, user_id)
    return await permission_service.list_for_user(db, user_id, page, size)
