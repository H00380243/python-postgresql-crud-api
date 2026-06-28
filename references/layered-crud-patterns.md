# Layered CRUD Patterns

Use this reference when a Python/PostgreSQL project does not already have a strong CRUD convention. If the project has existing patterns, follow the project instead.

## FastAPI + SQLAlchemy 2.x async baseline

Assume:

- `AsyncSession` is provided by a dependency such as `get_db` or `get_session`.
- Pydantic v2 schemas are used.
- The API layer depends on a service object, or instantiates the service with a repository/session in the same style as the project.

### Suggested files for a `User` model

```text
app/schemas/user.py
app/db/users.py
app/services/users.py
app/api/users.py
```

Use plural module names only if the project already does. Otherwise mirror existing feature names.

## Schema pattern

```python
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field

class UserCreate(BaseModel):
    email: str
    name: str | None = None

class UserUpdate(BaseModel):
    email: str | None = None
    name: str | None = None

class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    name: str | None
    created_at: datetime
```

Rules:

- Exclude primary keys and server-managed timestamps from create/update schemas.
- For PATCH, build update dict with `payload.model_dump(exclude_unset=True)`.
- If the project uses Pydantic v1, use `class Config: orm_mode = True` instead of `ConfigDict`.

## DB layer pattern

```python
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User

class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, data: dict) -> User:
        user = User(**data)
        self.session.add(user)
        await self.session.flush()
        await self.session.refresh(user)
        return user

    async def get(self, user_id: int) -> User | None:
        return await self.session.get(User, user_id)

    async def list(self, *, limit: int, offset: int) -> list[User]:
        result = await self.session.execute(
            select(User).order_by(User.id).limit(limit).offset(offset)
        )
        return list(result.scalars().all())

    async def update(self, user: User, data: dict) -> User:
        for key, value in data.items():
            setattr(user, key, value)
        await self.session.flush()
        await self.session.refresh(user)
        return user

    async def delete(self, user: User) -> None:
        await self.session.delete(user)
        await self.session.flush()
```

Rules:

- Return `None` for missing rows; do not raise HTTP exceptions.
- Use `flush()` in repositories when the surrounding dependency/service owns commit.
- Use `commit()` here only if the project consistently commits inside repositories.
- Add `get_by_<unique_field>` helpers when create/update need conflict checks.

## Service layer pattern

```python
class NotFoundError(Exception):
    pass

class ConflictError(Exception):
    pass

class UserService:
    def __init__(self, repo: UserRepository) -> None:
        self.repo = repo

    async def create_user(self, data: UserCreate) -> User:
        # Add uniqueness checks here if needed.
        return await self.repo.create(data.model_dump())

    async def get_user(self, user_id: int) -> User:
        user = await self.repo.get(user_id)
        if user is None:
            raise NotFoundError("User not found")
        return user

    async def list_users(self, *, limit: int, offset: int) -> list[User]:
        return await self.repo.list(limit=limit, offset=offset)

    async def update_user(self, user_id: int, data: UserUpdate) -> User:
        user = await self.get_user(user_id)
        values = data.model_dump(exclude_unset=True)
        if not values:
            return user
        return await self.repo.update(user, values)

    async def delete_user(self, user_id: int) -> None:
        user = await self.get_user(user_id)
        await self.repo.delete(user)
```

Rules:

- Put existence and conflict decisions here.
- Keep framework-specific exceptions out unless the existing project already uses them in services.
- If commit is service-owned in the project, wrap mutating methods with commit/rollback according to local conventions.

## API layer pattern

```python
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/users", tags=["users"])

@router.post("", response_model=UserRead, status_code=status.HTTP_201_CREATED)
async def create_user(payload: UserCreate, session: AsyncSession = Depends(get_session)):
    service = UserService(UserRepository(session))
    try:
        return await service.create_user(payload)
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

@router.get("/{user_id}", response_model=UserRead)
async def get_user(user_id: int, session: AsyncSession = Depends(get_session)):
    service = UserService(UserRepository(session))
    try:
        return await service.get_user(user_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

@router.get("", response_model=list[UserRead])
async def list_users(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
):
    service = UserService(UserRepository(session))
    return await service.list_users(limit=limit, offset=offset)

@router.patch("/{user_id}", response_model=UserRead)
async def update_user(user_id: int, payload: UserUpdate, session: AsyncSession = Depends(get_session)):
    service = UserService(UserRepository(session))
    try:
        return await service.update_user(user_id, payload)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(user_id: int, session: AsyncSession = Depends(get_session)):
    service = UserService(UserRepository(session))
    try:
        await service.delete_user(user_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
```

Rules:

- Prefer a project dependency like `get_user_service` if one exists; do not duplicate object construction everywhere when the project has dependency factories.
- Map application/domain errors to HTTP errors at the boundary.
- Keep response envelopes, tags, prefixes, auth dependencies, and router registration consistent with existing APIs.

## Sync SQLAlchemy adjustments

- Use `Session` instead of `AsyncSession`.
- Remove `async`/`await`.
- Use `session.execute(...)`, `session.get(...)`, `session.flush()`, `session.refresh(obj)`.

## Raw SQL / psycopg adjustments

- Keep SQL in db layer only.
- Use parameterized queries (`%s` or named parameters depending on driver), never f-strings for values.
- Return typed rows or dictionaries, then map to schemas at the boundary used by the project.

## PostgreSQL-specific considerations

- For UUID primary keys, use `uuid.UUID` in schemas and path params.
- For JSONB, map to `dict[str, Any]` unless project has a typed schema.
- For arrays, use `list[T]`.
- For `numeric`, prefer `Decimal`.
- For soft delete (`deleted_at`, `is_deleted`), list/get should filter deleted rows and delete should update the flag/timestamp.
- For tenant-scoped tables (`tenant_id`, `organization_id`), include tenant constraints in every db query and never accept tenant ownership fields blindly from client input.
