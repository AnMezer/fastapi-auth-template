from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from src.core.base_model import Base, UTCDateTime


class OrderItem(Base):
    """Модель без __tablename__: имя таблицы генерируется из имени класса."""

    title: Mapped[str] = mapped_column()


class Category(Base):
    """Модель с окончанием на y: множественное число через ies."""

    title: Mapped[str] = mapped_column()


class Box(Base):
    """Модель с окончанием на x: множественное число через es."""

    title: Mapped[str] = mapped_column()


class ExplicitName(Base):
    """Модель с явным __tablename__: автогенерация не применяется."""

    __tablename__ = 'custom_table'

    title: Mapped[str] = mapped_column()


class AbstractThing(Base):
    """Абстрактная модель: своей таблицы и __tablename__ не получает."""

    __abstract__ = True

    title: Mapped[str] = mapped_column()


class Payment(AbstractThing):
    """Наследник абстрактной модели получает имя таблицы по своему классу."""


def test_table_name_generated_from_class_name() -> None:
    """__tablename__: CamelCase в snake_case и множественное число."""
    assert OrderItem.__tablename__ == 'order_items'


def test_table_name_plural_rules() -> None:
    """Окончания y и x дают ies и es."""
    assert Category.__tablename__ == 'categories'
    assert Box.__tablename__ == 'boxes'


def test_explicit_tablename_is_kept() -> None:
    """Явно заданный __tablename__ не перетирается."""
    assert ExplicitName.__tablename__ == 'custom_table'


def test_abstract_class_gets_no_table() -> None:
    """У абстрактного класса нет ни таблицы, ни сгенерированного __tablename__."""
    assert '__tablename__' not in AbstractThing.__dict__
    assert not hasattr(AbstractThing, '__table__')


def test_abstract_subclass_generates_own_table_name() -> None:
    """Наследник абстрактной модели получает своё имя таблицы."""
    assert Payment.__tablename__ == 'payments'


class TimedEvent(Base):
    """Модель с datetime-полями для проверки UTCDateTime."""

    title: Mapped[str] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(UTC))
    deleted_at: Mapped[datetime | None] = mapped_column(default=None)


def test_datetime_columns_use_utc_type() -> None:
    """Mapped[datetime] и Mapped[datetime | None] получают тип UTCDateTime."""
    columns = TimedEvent.__table__.c

    assert isinstance(columns.created_at.type, UTCDateTime)
    assert isinstance(columns.deleted_at.type, UTCDateTime)


async def test_datetime_roundtrip_is_aware_utc(
    session_maker: async_sessionmaker[AsyncSession],
) -> None:
    """После чтения из БД datetime остаётся aware в UTC (и на SQLite тоже)."""
    moment = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    async with session_maker() as session:
        event = TimedEvent(title='probe', created_at=moment)
        session.add(event)
        await session.commit()
        event_id = event.id

    async with session_maker() as session:
        loaded = await session.get(TimedEvent, event_id)

    assert loaded is not None
    assert loaded.created_at == moment
    assert loaded.created_at.tzinfo is UTC
    assert loaded.deleted_at is None


async def test_naive_datetime_is_stored_as_utc(
    session_maker: async_sessionmaker[AsyncSession],
) -> None:
    """Naive datetime при записи считается UTC и читается aware."""
    naive = datetime(2026, 1, 2, 3, 4, 5)  # noqa: DTZ001  # наивное время проверяется
    async with session_maker() as session:
        event = TimedEvent(title='naive', created_at=naive)
        session.add(event)
        await session.commit()
        event_id = event.id

    async with session_maker() as session:
        loaded = await session.get(TimedEvent, event_id)

    assert loaded is not None
    assert loaded.created_at == naive.replace(tzinfo=UTC)
    assert loaded.created_at.tzinfo is UTC
