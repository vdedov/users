import logging
import uuid as _uuid
from math import ceil

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.permission import Permission
from app.schemas.permission import PermissionCreate, PaginatedPermissionResponse, PermissionResponse

logger = logging.getLogger(__name__)


class PermissionService:

    async def grant(self, db: AsyncSession, data: PermissionCreate) -> Permission:
        result = await db.execute(
            select(Permission).where(
                Permission.user_id == data.user_id,
                Permission.resource == data.resource,
                Permission.action == data.action.value,
            )
        )
        existing = result.scalar_one_or_none()
        if existing:
            return existing

        perm = Permission(
            user_id=data.user_id,
            resource=data.resource,
            action=data.action.value,
        )
        db.add(perm)
        await db.commit()
        await db.refresh(perm)
        return perm

    async def revoke(self, db: AsyncSession, permission_id: _uuid.UUID) -> None:
        result = await db.execute(
            select(Permission).where(Permission.id == permission_id)
        )
        perm = result.scalar_one_or_none()
        if not perm:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Permission not found"
            )
        await db.delete(perm)
        await db.commit()

    async def list_for_user(
        self,
        db: AsyncSession,
        user_id: _uuid.UUID,
        page: int,
        size: int,
    ) -> PaginatedPermissionResponse:
        count_result = await db.execute(
            select(func.count()).select_from(Permission).where(Permission.user_id == user_id)
        )
        total: int = count_result.scalar_one()

        offset = (page - 1) * size
        items_result = await db.execute(
            select(Permission)
            .where(Permission.user_id == user_id)
            .offset(offset)
            .limit(size)
        )
        items = items_result.scalars().all()

        return PaginatedPermissionResponse(
            items=[PermissionResponse.model_validate(p) for p in items],
            total=total,
            page=page,
            size=size,
            pages=ceil(total / size) if total > 0 else 1,
        )
