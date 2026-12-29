import asyncio
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import pytest
from pydantic import BaseModel
from sqlalchemy import ForeignKey, String, delete, text
from sqlalchemy.exc import IntegrityError, InvalidRequestError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship, selectinload

from src.core.base_model import Base
from src.core.logging import configure_logging
from src.crud import CRUDBase


class _Item(Base):
    """Тестовая сущность для проверки CRUD: id (uuid7) наследуется от Base."""

    __tablename__ = 'test_items'

    title: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str | None] = mapped_column(String(255), default=None)
    is_active: Mapped[bool] = mapped_column(default=True)
    notes: Mapped[list['_Note']] = relationship(lazy='raise', back_populates='item')


class _Note(Base):
    """Дочерняя тестовая сущность для проверки load_options."""

    __tablename__ = 'test_notes'

    item_id: Mapped[UUID] = mapped_column(ForeignKey('test_items.id'))
    body: Mapped[str] = mapped_column(String(100))

    item: Mapped[_Item] = relationship(back_populates='notes')


class _ItemCreate(BaseModel):
    """Схема создания тестовой сущности."""

    title: str
    description: str | None = None
    is_active: bool = True


class _ItemUpdate(BaseModel):
    """Схема частичного обновления тестовой сущности."""

    title: str | None = None
    description: str | None = None
    is_active: bool | None = None


class _ItemCRUD(CRUDBase[_Item, _ItemCreate, _ItemUpdate]):
    """CRUD тестовой сущности без предзагрузки связей."""

    model = _Item


class _ItemWithNotesCRUD(CRUDBase[_Item, _ItemCreate, _ItemUpdate]):
    """CRUD тестовой сущности с предзагрузкой заметок."""

    model = _Item
    load_options = (selectinload(_Item.notes),)


@pytest.fixture(autouse=True)
async def _clean_test_tables(engine: AsyncEngine) -> AsyncIterator[None]:
    """Очищает таблицы тестовых моделей перед каждым тестом."""
    async with engine.begin() as connection:
        if engine.dialect.name == 'sqlite':
            await connection.execute(delete(_Note))
            await connection.execute(delete(_Item))
        else:
            await connection.execute(
                text('TRUNCATE TABLE test_notes, test_items RESTART IDENTITY CASCADE')
            )
    yield


async def test_create_get_update_delete_cycle(
    db_session: AsyncSession,
) -> None:
    """Цикл create, get, update (только переданные поля), delete."""
    crud = _ItemCRUD()

    item = await crud.create(
        db_session, _ItemCreate(title='Первый', description='описание')
    )

    assert isinstance(item.id, UUID)
    assert item.title == 'Первый'
    assert item.is_active is True

    found = await crud.get(db_session, item.id, for_update=False)
    assert found is not None
    assert found.title == 'Первый'

    updated = await crud.update(db_session, found, _ItemUpdate(description='новое'))
    assert updated.title == 'Первый'
    assert updated.description == 'новое'

    await crud.delete(db_session, updated)
    assert await crud.get(db_session, item.id, for_update=False) is None


async def test_commit_false_keeps_transaction_open(
    db_session: AsyncSession, session_maker: async_sessionmaker[AsyncSession]
) -> None:
    """commit=False: в другой сессии данные видны только после commit."""
    crud = _ItemCRUD()

    item = await crud.create(db_session, _ItemCreate(title='Черновик'), commit=False)
    assert item.id is not None

    async with session_maker() as other_session:
        assert await crud.get(other_session, item.id, for_update=False) is None

    await db_session.commit()

    async with session_maker() as other_session:
        assert await crud.get(other_session, item.id, for_update=False) is not None


async def test_get_all_filters_and_pagination(
    db_session: AsyncSession,
) -> None:
    """get_all: фильтры по колонкам, пагинация, неизвестный фильтр даёт ValueError."""
    crud = _ItemCRUD()
    for index in range(5):
        await crud.create(
            db_session,
            _ItemCreate(title=f'item-{index}', is_active=index % 2 == 0),
        )

    active = await crud.get_all(db_session, filters={'is_active': True})
    assert {item.title for item in active} == {'item-0', 'item-2', 'item-4'}

    all_items = await crud.get_all(db_session)
    page = await crud.get_all(db_session, limit=2, offset=1)
    all_titles = [item.title for item in all_items]
    page_titles = [item.title for item in page]

    assert len(all_items) == 5
    assert len(page_titles) == 2
    assert page_titles == all_titles[1:3]

    with pytest.raises(ValueError, match='неизвестное поле'):
        await crud.get_all(db_session, filters={'missing': 1})


async def test_get_missing_id_returns_none(db_session: AsyncSession) -> None:
    """get по несуществующему id возвращает None."""
    crud = _ItemCRUD()

    assert await crud.get(db_session, uuid4(), for_update=False) is None


async def test_get_for_update_returns_object(db_session: AsyncSession) -> None:
    """get с for_update=True возвращает объект и не ломается на SQLite."""
    crud = _ItemCRUD()
    item = await crud.create(db_session, _ItemCreate(title='Блокировка'))

    found = await crud.get(db_session, item.id, for_update=True)

    assert found is not None
    assert found.id == item.id


async def test_get_for_update_locks_row_on_postgres(
    db_session: AsyncSession,
    session_maker: async_sessionmaker[AsyncSession],
    engine: AsyncEngine,
) -> None:
    """for_update=True держит блокировку строки до commit на PostgreSQL."""
    if engine.dialect.name != 'postgresql':
        pytest.skip('FOR UPDATE проверяется только на PostgreSQL')
    crud = _ItemCRUD()
    item = await crud.create(db_session, _ItemCreate(title='Блокировка'))
    locked = await crud.get(db_session, item.id, for_update=True)
    assert locked is not None

    async def _update_in_other_session() -> None:
        """Обновляет строку из второй сессии после снятия блокировки."""
        async with session_maker() as other:
            obj = await crud.get(other, item.id, for_update=True)
            assert obj is not None
            await crud.update(other, obj, _ItemUpdate(description='после блокировки'))

    task = asyncio.create_task(_update_in_other_session())
    await asyncio.sleep(0.05)
    assert not task.done()
    await db_session.commit()
    await asyncio.wait_for(task, timeout=5)
    async with session_maker() as verify_session:
        stored = await crud.get(verify_session, item.id, for_update=False)
    assert stored is not None
    assert stored.description == 'после блокировки'


async def test_load_options_preloads_relation(
    db_session: AsyncSession, session_maker: async_sessionmaker[AsyncSession]
) -> None:
    """load_options подгружает связь; без него обращение к связи падает."""
    created = await _ItemCRUD().create(db_session, _ItemCreate(title='С заметкой'))
    db_session.add(_Note(item_id=created.id, body='заметка'))
    await db_session.commit()

    async with session_maker() as plain_session:
        plain = await _ItemCRUD().get(plain_session, created.id, for_update=False)
        assert plain is not None
        with pytest.raises(InvalidRequestError, match="lazy='raise'"):
            _ = plain.notes

    async with session_maker() as loaded_session:
        loaded = await _ItemWithNotesCRUD().get(
            loaded_session, created.id, for_update=False
        )
        assert loaded is not None
        assert [note.body for note in loaded.notes] == ['заметка']


async def test_load_options_applies_to_get_all(
    db_session: AsyncSession, session_maker: async_sessionmaker[AsyncSession]
) -> None:
    """load_options предзагружает связь и в get_all, а не только в get."""
    created = await _ItemCRUD().create(db_session, _ItemCreate(title='Список'))
    db_session.add(_Note(item_id=created.id, body='заметка'))
    await db_session.commit()

    async with session_maker() as loaded_session:
        items = await _ItemWithNotesCRUD().get_all(loaded_session)

        assert [item.title for item in items] == ['Список']
        assert [note.body for note in items[0].notes] == ['заметка']


async def test_integrity_error_propagates(db_session: AsyncSession) -> None:
    """IntegrityError (дубль уникального поля) не глотается внутри CRUD."""
    crud = _ItemCRUD()
    await crud.create(db_session, _ItemCreate(title='Дубль'))

    with pytest.raises(IntegrityError):
        await crud.create(db_session, _ItemCreate(title='Дубль'))

    await db_session.rollback()


async def test_mutations_are_logged(
    capsys: pytest.CaptureFixture[str], db_session: AsyncSession
) -> None:
    """create/update/delete пишут событие {таблица}.{действие} с obj_id."""
    configure_logging(level='INFO', output='console')
    crud = _ItemCRUD()

    item = await crud.create(db_session, _ItemCreate(title='Лог'))
    updated = await crud.update(db_session, item, _ItemUpdate(description='описание'))
    await crud.delete(db_session, updated)

    output = capsys.readouterr().out

    assert 'test_items.create' in output
    assert 'test_items.update' in output
    assert 'test_items.delete' in output


def test_subclass_without_model_raises() -> None:
    """Наследник без атрибута model падает при создании класса."""
    with pytest.raises(TypeError, match='model'):

        class _BrokenCRUD(CRUDBase[_Item, _ItemCreate, _ItemUpdate]):
            """Наследник без модели (ожидается TypeError)."""
