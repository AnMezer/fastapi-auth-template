from typing import Any
from uuid import UUID

from fastapi_fullauth.adapters import SQLAlchemyAdapter
from fastapi_fullauth.types import UserSchema
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.exceptions.users import UserNotFoundError
from src.models.user import User


class UserCRUD:
    """CRUD пользователей: прячет fastapi_fullauth.

    Операции с пользователем делегируются адаптеру библиотеки и не блокируют
    строку, список строится своим `select(User)` в сессии из ручки.
    """

    def __init__(self, adapter: SQLAlchemyAdapter) -> None:
        """Сохраняет адаптер: через него идут операции с пользователями."""
        self._adapter = adapter

    async def get(self, user_id: UUID) -> UserSchema | None:
        """Возвращает пользователя по id или None, если его нет."""
        return await self._adapter.get_user_by_id(user_id)

    async def get_roles(self, user_id: UUID) -> list[str]:
        """Возвращает имена ролей пользователя."""
        return await self._adapter.get_user_roles(user_id)

    async def get_all(
        self, session: AsyncSession, *, limit: int, offset: int
    ) -> list[User]:
        """Возвращает ORM-модели постранично; порядок по id (uuid7 - по времени)."""
        query = select(User).order_by(User.id).offset(offset).limit(limit)
        result = await session.execute(query)
        return list(result.scalars().all())

    async def update(self, user_id: UUID, data: dict[str, Any]) -> UserSchema:
        """Обновляет переданные поля пользователя и возвращает его."""
        try:
            return await self._adapter.update_user(user_id, data)
        except ValueError as exc:
            raise UserNotFoundError() from exc

    async def delete(self, user_id: UUID) -> None:
        """Удаляет пользователя по id."""
        await self._adapter.delete_user(user_id)
