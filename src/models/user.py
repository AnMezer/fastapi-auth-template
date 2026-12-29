from fastapi_fullauth.models.sqlalchemy import (
    RefreshTokenMixin,
    RoleMixin,
    UserMixin,
    UserRoleMixin,
)
from sqlalchemy.orm import Mapped, relationship

from src.core.base_model import PreBase


class RefreshToken(RefreshTokenMixin, PreBase):
    """Refresh-токен пользователя (поля из RefreshTokenMixin)."""


class Role(RoleMixin, PreBase):
    """Роль пользователя (поля из RoleMixin)."""


class UserRole(UserRoleMixin, PreBase):
    """Связь пользователя с ролью (поля из UserRoleMixin)."""


class User(UserMixin, PreBase):
    """Пользователь: поля из UserMixin, роли и refresh-токены."""

    # UserMixin: id, email, hashed_password, is_active, is_verified,
    # is_superuser, created_at

    roles: Mapped[list[Role]] = relationship(
        secondary='fullauth_user_roles', lazy='selectin'
    )
    refresh_tokens: Mapped[list[RefreshToken]] = relationship(
        lazy='raise', passive_deletes=True
    )
