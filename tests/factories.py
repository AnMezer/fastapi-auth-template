"""Фабрики тестовых сущностей поверх адаптера."""

from collections.abc import Awaitable, Callable

from fastapi_fullauth.adapters import SQLAlchemyAdapter
from fastapi_fullauth.core.crypto import ahash_password
from fastapi_fullauth.types import CreateUserSchema, UserSchema

from tests.data.users import UserData

UserFactory = Callable[[UserData], Awaitable[UserSchema]]


def build_user_factory(adapter: SQLAlchemyAdapter) -> UserFactory:
    """Создаёт фабрику, которая хеширует пароль и создаёт пользователя в БД."""

    async def _create_user(data: UserData) -> UserSchema:
        hashed_password = await ahash_password(data.password)
        return await adapter.create_user(
            CreateUserSchema(email=data.email, password=data.password),
            hashed_password=hashed_password,
        )

    return _create_user
