import asyncio
import logging
import re
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi_fullauth.adapters import SQLAlchemyAdapter
from fastapi_fullauth.core.tokens import create_blacklist
from fastapi_fullauth.fullauth import FullAuth
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from testcontainers.community.postgres import PostgresContainer

from src import main
from src.core import db as db_module
from src.core.base_model import PreBase
from src.core.config import settings
from src.core.db import enable_sqlite_foreign_keys
from src.core.logging import configure_logging
from src.services import auth as auth_service
from tests.factories import UserFactory, build_user_factory

# Тесты пишут логи только в консоль, а не в боевой logs/app.log из infra/.env.
configure_logging(output='console')

# Образ Postgres читается из infra/docker-compose.yml, чтобы версии не разъезжались.
COMPOSE_FILE = Path(__file__).resolve().parents[1] / 'infra' / 'docker-compose.yml'
POSTGRES_IMAGE_RE = re.compile(r'^\s*image:\s*(postgres:\S+)\s*$', re.MULTILINE)


def _postgres_image() -> str:
    """Читает тег образа Postgres из сервиса db в infra/docker-compose.yml."""
    compose = COMPOSE_FILE.read_text(encoding='utf-8')
    match = POSTGRES_IMAGE_RE.search(compose)
    assert match is not None, f'Образ postgres не найден в {COMPOSE_FILE}'
    return match.group(1)


POSTGRES_IMAGE = _postgres_image()
TEST_DB_USER = 'test_user'
TEST_DB_PASSWORD = 'test_password'
TEST_DB_NAME = 'test_db'
# Таблицы приложения: очищаются перед каждым тестом.
APP_TABLES = (
    'fullauth_user_roles',
    'fullauth_roles',
    'fullauth_refresh_tokens',
    'fullauth_users',
)


@pytest.fixture(autouse=True)
def _restore_root_logger() -> Iterator[None]:
    """Возвращает корневой логгер в исходное состояние после теста."""
    root = logging.getLogger()
    handlers = list(root.handlers)
    level = root.level
    yield
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    for handler in handlers:
        root.addHandler(handler)
    root.setLevel(level)


async def _create_schema(database_url: str) -> None:
    """Создаёт таблицы моделей в тестовой БД контейнера."""
    schema_engine = create_async_engine(database_url)
    async with schema_engine.begin() as connection:
        await connection.run_sync(PreBase.metadata.create_all)
    await schema_engine.dispose()


@pytest.fixture(scope='session')
def test_db_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """Тестовая БД по DB_BACKEND: Postgres в контейнере или файл SQLite.

    Для postgres контейнер стартует и останавливается автоматически (нужен Docker).
    Для sqlite Docker не нужен: база создаётся во временной папке.
    """
    if settings.db_backend == 'sqlite':
        db_path = tmp_path_factory.mktemp('sqlite') / 'test.sqlite3'
        database_url = f'sqlite+aiosqlite:///{db_path}'
        asyncio.run(_create_schema(database_url))
        yield database_url
        return

    with PostgresContainer(
        image=POSTGRES_IMAGE,
        username=TEST_DB_USER,
        password=TEST_DB_PASSWORD,
        dbname=TEST_DB_NAME,
        driver='asyncpg',
    ) as container:
        database_url = container.get_connection_url()
        asyncio.run(_create_schema(database_url))
        yield database_url


@pytest.fixture
async def engine(test_db_url: str) -> AsyncIterator[AsyncEngine]:
    """Движок на тестовой БД."""
    test_engine = create_async_engine(test_db_url, pool_pre_ping=True)
    if settings.db_backend == 'sqlite':
        enable_sqlite_foreign_keys(test_engine)
    yield test_engine
    await test_engine.dispose()


@pytest.fixture(autouse=True)
async def _clean_database(engine: AsyncEngine) -> AsyncIterator[None]:
    """Очищает таблицы перед каждым тестом: тесты не зависят друг от друга."""
    async with engine.begin() as connection:
        if engine.dialect.name == 'sqlite':
            for table_name in APP_TABLES:
                await connection.execute(PreBase.metadata.tables[table_name].delete())
        else:
            await connection.execute(
                text(f'TRUNCATE TABLE {", ".join(APP_TABLES)} RESTART IDENTITY CASCADE')
            )
    yield


@pytest.fixture
def session_maker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Фабрика сессий."""
    return async_sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture
async def db_session(
    session_maker: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    """Сессия для прямых проверок содержимого тестовой БД."""
    async with session_maker() as session:
        yield session


@pytest.fixture
def adapter(
    monkeypatch: pytest.MonkeyPatch,
    session_maker: async_sessionmaker[AsyncSession],
) -> SQLAlchemyAdapter:
    """Реальный адаптер и DBSession, направленные на тестовую БД."""
    monkeypatch.setattr(auth_service.adapter, '_session_maker', session_maker)
    monkeypatch.setattr(db_module, 'session_maker', session_maker)
    return auth_service.adapter


class _NoopRateLimiter:
    """Заглушка rate limiter'а."""

    async def check(self, route_name: str, client_ip: str) -> None:
        return None

    async def aclose(self) -> None:
        return None


@pytest.fixture
def fullauth(monkeypatch: pytest.MonkeyPatch, adapter: SQLAlchemyAdapter) -> FullAuth:
    """FullAuth для тестов: rate limit, lockout и blacklist в памяти, без Redis."""
    monkeypatch.setattr(auth_service.fullauth, 'auth_rate_limiter', _NoopRateLimiter())
    monkeypatch.setattr(auth_service.fullauth, 'lockout', None)
    memory_config = auth_service.fullauth.config.model_copy(
        update={'BLACKLIST_BACKEND': 'memory'}
    )
    monkeypatch.setattr(
        auth_service.fullauth.token_engine, 'blacklist', create_blacklist(memory_config)
    )
    return auth_service.fullauth


@pytest.fixture
def app(adapter: SQLAlchemyAdapter, fullauth: FullAuth) -> FastAPI:
    """Приложение FastAPI"""
    return main.app


@pytest.fixture
def user_factory(adapter: SQLAlchemyAdapter) -> UserFactory:
    """Фабрика пользователей."""
    return build_user_factory(adapter)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    """HTTP-клиент поверх ASGI-приложения (lifespan не запускается)."""
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url='http://testserver'
    ) as http_client:
        yield http_client
