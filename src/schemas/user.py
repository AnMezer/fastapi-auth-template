from uuid import UUID

from pydantic import BaseModel, ConfigDict


class UserId(BaseModel):
    "Базовая схема пользователя"

    model_config = ConfigDict(from_attributes=True)

    id: UUID


class UserRead(UserId):
    """Профиль пользователя: поля UserSchema из fastapi_fullauth."""

    email: str
    is_active: bool
    is_verified: bool
    is_superuser: bool


class UserPublicRead(UserId):
    """Публичные данные чужого пользователя: пока только id."""
