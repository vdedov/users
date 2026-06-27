# OpenAPI / Swagger Conventions for FastAPI

Use this file when documenting endpoints for FastAPI with full OpenAPI annotations.

---

## Endpoint Annotation Template

```python
@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user",
    description="Creates a new user account. Email must be unique.",
    responses={
        409: {"description": "Email already registered", "content": {"application/json": {"example": {"detail": "Email already exists"}}}},
        422: {"description": "Validation error"},
    },
    tags=["Auth"],
)
async def register(payload: RegisterRequest, db: AsyncSession = Depends(get_db)):
    ...
```

---

## Response Model Conventions

```python
# schemas/user.py
class UserResponse(BaseModel):
    id: UUID
    email: EmailStr
    first_name: str | None
    last_name: str | None
    is_active: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
```

Always use `from_attributes=True` for ORM models.

---

## Error Response Schema

Document a consistent error shape across all endpoints:

```python
class ErrorResponse(BaseModel):
    detail: str

# Use in router:
responses={
    401: {"model": ErrorResponse},
    403: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
}
```

---

## Tag Groups (for Swagger sidebar)

```python
app = FastAPI(
    openapi_tags=[
        {"name": "Auth", "description": "Registration, login, token refresh, logout"},
        {"name": "Users", "description": "Profile management and password changes"},
        {"name": "Permissions", "description": "Resource access control"},
    ]
)
```

---

## Pagination Schema

```python
class PaginatedResponse(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    size: int
    pages: int
```

Query params convention:
```
GET /api/v1/users?page=1&size=20
```
