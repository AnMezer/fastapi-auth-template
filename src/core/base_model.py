import re
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import DateTime, MetaData, TypeDecorator, Uuid
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from uuid_utils import uuid7

_SNAKE_FIRST = re.compile(r'(.)([A-Z][a-z]+)')
_SNAKE_SECOND = re.compile(r'([a-z0-9])([A-Z])')

# Явные имена индексов и констрейнтов, чтобы миграции не зависели от автогенерации.
NAMING_CONVENTION = {
    'ix': 'ix_%(column_0_label)s',
    'uq': 'uq_%(table_name)s_%(column_0_name)s',
    'ck': 'ck_%(table_name)s_%(constraint_name)s',
    'fk': 'fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s',
    'pk': 'pk_%(table_name)s',
}


class UTCDateTime(TypeDecorator[datetime]):
    """datetime с таймзоной UTC: SQLite отдаёт naive-значения, приводим к aware."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(
        self, value: datetime | None, dialect: Dialect
    ) -> datetime | None:
        """Переводит значение в UTC перед записью в БД."""
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    def process_result_value(
        self, value: datetime | None, dialect: Dialect
    ) -> datetime | None:
        """Возвращает значение из БД как aware: naive считаем UTC."""
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


def _table_name(class_name: str) -> str:
    """Строит имя таблицы из имени класса: OrderItem -> order_items."""
    snake = _SNAKE_FIRST.sub(r'\1_\2', class_name)
    snake = _SNAKE_SECOND.sub(r'\1_\2', snake).lower()
    if snake.endswith(('s', 'x', 'z', 'ch', 'sh')):
        return f'{snake}es'
    if len(snake) > 1 and snake.endswith('y') and snake[-2] not in 'aeiou':
        return f'{snake[:-1]}ies'
    return f'{snake}s'


class PreBase(DeclarativeBase):
    """Базовый класс для всех моделей; datetime-поля получают UTCDateTime (UTC)."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)

    # SQLAlchemy читает карту типов как обычный class attribute.
    type_annotation_map = {datetime: UTCDateTime}  # noqa: RUF012


class Base(PreBase):
    """Базовый класс для своих моделей: первичный ключ id (uuid7) и автоимя таблицы."""

    __abstract__ = True

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid7)

    def __init_subclass__(cls, **kwargs: object) -> None:
        """Генерирует __tablename__ из имени класса, если он не задан явно."""
        if not cls.__dict__.get('__abstract__') and '__tablename__' not in cls.__dict__:
            cls.__tablename__ = _table_name(cls.__name__)
        super().__init_subclass__(**kwargs)
