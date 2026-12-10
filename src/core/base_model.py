from datetime import UTC, datetime

from sqlalchemy.orm import DeclarativeBase


class PreBase(DeclarativeBase):
    """Базовый класс для всех моделей."""
