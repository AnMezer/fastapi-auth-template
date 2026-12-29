from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy import event
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import ConnectionPoolEntry

from src.core.config import settings


def enable_sqlite_foreign_keys(engine: AsyncEngine) -> None:
    """Включает PRAGMA foreign_keys для SQLite: каскады и проверки FK."""

    @event.listens_for(engine.sync_engine, 'connect')
    def _set_foreign_keys(
        dbapi_connection: DBAPIConnection,
        connection_record: ConnectionPoolEntry,
    ) -> None:
        """Включает PRAGMA foreign_keys при подключении к SQLite."""
        cursor = dbapi_connection.cursor()
        cursor.execute('PRAGMA foreign_keys=ON')
        cursor.close()


def _create_engine() -> AsyncEngine:
    """Создаёт движок: postgres с настройками пула, sqlite с дефолтами SQLAlchemy."""
    if settings.db_backend == 'postgres':
        return create_async_engine(
            url=settings.database_url,
            pool_pre_ping=True,
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
            pool_recycle=settings.db_pool_recycle,
            pool_timeout=settings.db_pool_timeout,
        )
    return create_async_engine(url=settings.database_url, pool_pre_ping=True)


async_engine = _create_engine()

if settings.db_backend == 'sqlite':
    enable_sqlite_foreign_keys(async_engine)

session_maker: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=async_engine, expire_on_commit=False
)


async def get_session() -> AsyncIterator[AsyncSession]:
    """Получение асинхронной сессии для FastAPI Depends."""
    async with session_maker() as session:
        try:
            yield session
        except SQLAlchemyError:
            await session.rollback()
            raise


DBSession = Annotated[AsyncSession, Depends(get_session)]
