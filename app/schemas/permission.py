import enum
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class PermissionAction(str, enum.Enum):
    read = "read"
    write = "write"
    admin = "admin"


class PermissionCreate(BaseModel):
    user_id: UUID
    resource: str = Field(max_length=255)
    action: PermissionAction


class PermissionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    resource: str
    action: str
    created_at: datetime


class PaginatedPermissionResponse(BaseModel):
    items: list[PermissionResponse]
    total: int
    page: int
    size: int
    pages: int
