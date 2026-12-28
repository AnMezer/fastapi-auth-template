from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, model_validator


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
    """Публичные данные чужого пользователя: только id."""


class UserUpdate(BaseModel):
    """Для суперпользователя может изменить в пользователе: email и флаги."""

    model_config = ConfigDict(extra='forbid')

    email: EmailStr | None = None
    is_active: bool | None = None
    is_verified: bool | None = None

    @model_validator(mode='after')
    def _reject_nulls(self) -> Self:
        """Явный null не принимается: поле либо не передают, либо передают значение."""
        for name in self.model_fields_set:
            if getattr(self, name) is None:
                raise ValueError(f'Поле {name} не может быть null')
        return self
