import logging
import uuid as _uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.schemas.user import ChangePasswordRequest, UpdateUserRequest
from app.core.security import hash_password, verify_password

logger = logging.getLogger(__name__)


class UserService:
    async def get_by_id(self, db: AsyncSession, user_id: str | _uuid.UUID) -> User | None:
        uid = _uuid.UUID(str(user_id)) if not isinstance(user_id, _uuid.UUID) else user_id
        result = await db.execute(select(User).where(User.id == uid))
        return result.scalar_one_or_none()

    async def get_by_id_or_404(self, db: AsyncSession, user_id: str | _uuid.UUID) -> User:
        user = await self.get_by_id(db, user_id)
        if not user:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
        return user

    async def get_by_email(self, db: AsyncSession, email: str) -> User | None:
        result = await db.execute(select(User).where(User.email == email))
        return result.scalar_one_or_none()

    async def update(self, db: AsyncSession, user: User, data: UpdateUserRequest) -> User:
        fields = data.model_dump(exclude_unset=True)
        if not fields:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No fields to update")

        if "email" in fields and fields["email"] != user.email:
            existing = await self.get_by_email(db, fields["email"])
            if existing:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already exists")

        for field, value in fields.items():
            setattr(user, field, value)

        await db.commit()
        await db.refresh(user)
        return user

    async def change_password(
        self,
        db: AsyncSession,
        user: User,
        data: ChangePasswordRequest,
    ) -> None:
        if not verify_password(data.current_password, user.hashed_password):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is wrong"
            )
        if verify_password(data.new_password, user.hashed_password):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="New password must differ from current",
            )
        user.hashed_password = hash_password(data.new_password)
        await db.commit()
