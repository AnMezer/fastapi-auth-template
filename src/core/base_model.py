import re
from uuid import UUID

from sqlalchemy import Uuid
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from uuid_utils import uuid7

_SNAKE_FIRST = re.compile(r'(.)([A-Z][a-z]+)')
_SNAKE_SECOND = re.compile(r'([a-z0-9])([A-Z])')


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
    """Базовый класс для всех моделей."""


class Base(PreBase):
    """Базовый класс для своих моделей: первичный ключ id (uuid7) и автоимя таблицы."""

    __abstract__ = True

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid7)

    def __init_subclass__(cls, **kwargs: object) -> None:
        """Генерирует __tablename__ из имени класса, если он не задан явно."""
        if not cls.__dict__.get('__abstract__') and '__tablename__' not in cls.__dict__:
            cls.__tablename__ = _table_name(cls.__name__)
        super().__init_subclass__(**kwargs)
