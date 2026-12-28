from typing import Any
from uuid import UUID

from fastapi_fullauth.fullauth import FullAuth
from fastapi_fullauth.types import UserSchema
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.user import User
from src.services.auth import fullauth


class UserCRUD:
    """CRUD пользователей: прячет fastapi_fullauth.

    Операции с пользователем делегируются адаптеру библиотеки (`fullauth.adapter`),
    список строится своим `select(User)` в сессии, переданной из ручки.
    """

    def __init__(self, fullauth: FullAuth) -> None:
        """Сохраняет FullAuth: через него идут операции адаптера."""
        self._fullauth = fullauth

    async def get(self, user_id: UUID) -> UserSchema | None:
        """Возвращает пользователя по id или None, если его нет."""
        return await self._fullauth.adapter.get_user_by_id(user_id)

    async def get_roles(self, user_id: UUID) -> list[str]:
        """Возвращает имена ролей пользователя."""
        return await self._fullauth.adapter.get_user_roles(user_id)

    async def get_all(
        self, session: AsyncSession, *, limit: int, offset: int
    ) -> list[User]:
        """Возвращает ORM-модели постранично; порядок по id (uuid7 - по времени)."""
        query = select(User).order_by(User.id).offset(offset).limit(limit)
        result = await session.execute(query)
        return list(result.scalars().all())

    async def update(self, user_id: UUID, data: dict[str, Any]) -> UserSchema:
        """Обновляет переданные поля пользователя и возвращает его."""
        return await self._fullauth.adapter.update_user(user_id, data)

    async def delete(self, user_id: UUID) -> None:
        """Удаляет пользователя по id."""
        await self._fullauth.adapter.delete_user(user_id)


users_crud = UserCRUD(fullauth=fullauth)
