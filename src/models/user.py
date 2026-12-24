from fastapi_fullauth.models.sqlalchemy import (
    RefreshTokenMixin,
    RoleMixin,
    UserMixin,
    UserRoleMixin,
)
from sqlalchemy.orm import Mapped, relationship

from src.core.base_model import PreBase


class RefreshToken(RefreshTokenMixin, PreBase):
    pass


class Role(RoleMixin, PreBase):
    pass


class UserRole(UserRoleMixin, PreBase):
    pass


class User(UserMixin, PreBase):
    # UserMixin: id, email, hashed_password, is_active, is_verified,
    # is_superuser, created_at

    roles: Mapped[list[Role]] = relationship(
        secondary='fullauth_user_roles', lazy='selectin'
    )
    refresh_tokens: Mapped[list[RefreshToken]] = relationship(
        lazy='raise', passive_deletes=True
    )
