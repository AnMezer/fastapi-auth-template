from collections.abc import Mapping
from typing import ClassVar
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import ColumnElement, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute
from sqlalchemy.sql.base import ExecutableOption

from src.core.base_model import Base
from src.core.logging import get_logger

logger = get_logger(__name__)

_MUTATION_MESSAGES = {
    'create': 'Объект создан',
    'update': 'Объект обновлён',
    'delete': 'Объект удалён',
}


class CRUDBase[ModelT: Base, CreateT: BaseModel, UpdateT: BaseModel]:
    """Базовый CRUD для своих сущностей: get, get_all, create, update, delete.

    Модели наследуют `Base` из `src/core/base_model.py` (первичный ключ `id`: uuid7).
    Наследник на сущность задаёт модель и, при необходимости, предзагрузку связей::

        from sqlalchemy.orm import selectinload
        from src.crud import CRUDBase

        class OrderCRUD(CRUDBase[Order, OrderCreate, OrderUpdate]):
            model = Order
            load_options = (selectinload(Order.items),)

        order_crud = OrderCRUD()

    Вызовы в ручке (сессия из `DBSession`, по умолчанию CRUD сам коммитит)::

        obj = await order_crud.create(session, payload)
        obj = await order_crud.get(session, obj_id, for_update=False)  # или None
        items = await order_crud.get_all(session, filters={'is_active': True}, limit=10)
        obj = await order_crud.get(session, obj_id, for_update=True)
        obj = await order_crud.update(session, obj, payload)  # только переданные поля
        await order_crud.delete(session, obj)

    Несколько операций одной транзакцией: `commit=False` у методов и
    `await session.commit()` на вызывающей стороне. Ошибки БД не глотаются, их переводят
    `src/exceptions/handlers.py`; чтения не логируются, мутации пишут событие
    `{таблица}.{действие}` с `obj_id`.

    Для изменения объекта берите его в той же сессии с `for_update=True`; блокировка
    живёт до commit, поэтому `update`/`delete` с `commit=False` держат её до коммита
    вызывающей стороны. `delete` отдельную блокировку не требует.

    `get_all` возвращает плоский список без общего количества и сортировки;
    фильтры поддерживают только равенство (`==`) по колонкам модели.
    """

    model: type[ModelT]
    load_options: ClassVar[tuple[ExecutableOption, ...]] = ()

    def __init_subclass__(cls, **kwargs: object) -> None:
        """Требует, чтобы наследник задал модель атрибутом model."""
        super().__init_subclass__(**kwargs)
        if getattr(cls, 'model', None) is None:
            raise TypeError(f'{cls.__name__}: задайте модель атрибутом model')

    async def get(
        self,
        session: AsyncSession,
        obj_id: int | UUID | str,
        *,
        for_update: bool,
    ) -> ModelT | None:
        """Возвращает объект по id или None; for_update блокирует строку до commit."""
        query = select(self.model).where(self.model.id == obj_id)
        if for_update:
            query = query.with_for_update()
        if self.load_options:
            query = query.options(*self.load_options)
        result = await session.execute(query)
        return result.scalar_one_or_none()

    async def get_all(
        self,
        session: AsyncSession,
        *,
        filters: Mapping[str, object] | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[ModelT]:
        """Возвращает объекты с фильтрами по колонкам и необязательной пагинацией."""
        query = select(self.model)
        if filters:
            query = query.where(*self._filter_clauses(filters))
        if self.load_options:
            query = query.options(*self.load_options)
        if offset:
            query = query.offset(offset)
        if limit is not None:
            query = query.limit(limit)
        result = await session.execute(query)
        return list(result.scalars().all())

    async def create(
        self, session: AsyncSession, obj_in: CreateT, *, commit: bool = True
    ) -> ModelT:
        """Создаёт объект из схемы: flush, refresh, commit (если commit) и лог."""
        db_obj = self.model(**obj_in.model_dump())
        session.add(db_obj)
        await session.flush()
        await session.refresh(db_obj)
        if commit:
            await session.commit()
        self._log('create', db_obj.id)
        return db_obj

    async def update(
        self,
        session: AsyncSession,
        db_obj: ModelT,
        obj_in: UpdateT,
        *,
        commit: bool = True,
    ) -> ModelT:
        """Обновляет только переданные в схеме поля (PATCH-семантика)."""
        for field, value in obj_in.model_dump(exclude_unset=True).items():
            setattr(db_obj, field, value)
        session.add(db_obj)
        await session.flush()
        await session.refresh(db_obj)
        if commit:
            await session.commit()
        self._log('update', db_obj.id)
        return db_obj

    async def delete(
        self, session: AsyncSession, db_obj: ModelT, *, commit: bool = True
    ) -> None:
        """Удаляет объект из БД и пишет событие с его id."""
        obj_id = db_obj.id
        await session.delete(db_obj)
        await session.flush()
        if commit:
            await session.commit()
        self._log('delete', obj_id)

    def _filter_clauses(
        self, filters: Mapping[str, object]
    ) -> list[ColumnElement[bool]]:
        """Строит условия WHERE по колонкам модели; неизвестное имя даёт ValueError."""
        clauses: list[ColumnElement[bool]] = []
        for name, value in filters.items():
            column = getattr(self.model, name, None)
            if not isinstance(column, InstrumentedAttribute):
                raise ValueError(
                    f'{self.model.__name__}: неизвестное поле фильтра {name!r}'
                )
            clauses.append(column == value)
        return clauses

    def _log(self, action: str, obj_id: object) -> None:
        """Пишет событие мутации: ``{таблица}.{действие}`` с id объекта."""
        logger.info(
            _MUTATION_MESSAGES[action],
            extra={
                'event': f'{self.model.__tablename__}.{action}',
                'obj_id': obj_id,
            },
        )
