from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.pool import QueuePool

from src.core import db
from src.core.config import settings


def _patch_db_settings(monkeypatch: pytest.MonkeyPatch, **overrides: object) -> None:
    """Подменяет settings в src.core.db: база из текущих, поля из overrides."""
    stub = SimpleNamespace(
        db_backend=settings.db_backend,
        database_url=settings.database_url,
        db_pool_size=settings.db_pool_size,
        db_max_overflow=settings.db_max_overflow,
        db_pool_recycle=settings.db_pool_recycle,
        db_pool_timeout=settings.db_pool_timeout,
    )
    for name, value in overrides.items():
        setattr(stub, name, value)
    monkeypatch.setattr(db, 'settings', stub)


def test_postgres_engine_applies_pool_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Проводка: каждое поле Settings уходит в свой аргумент пула.

    Значения отличны от дефолтов SQLAlchemy (5/10/-1/30), иначе не отличить
    «параметр передан» от «сработал дефолт».
    """
    _patch_db_settings(
        monkeypatch,
        db_backend='postgres',
        database_url='postgresql+asyncpg://u:p@localhost:5432/test',
        db_pool_size=3,
        db_max_overflow=4,
        db_pool_recycle=60,
        db_pool_timeout=5,
    )

    pool = db._create_engine().pool

    assert isinstance(pool, QueuePool)
    assert pool.size() == 3
    assert getattr(pool, '_max_overflow', None) == 4
    assert getattr(pool, '_recycle', None) == 60
    assert getattr(pool, '_timeout', None) == 5
    assert getattr(pool, '_pre_ping', None) is True


async def test_sqlite_engine_ignores_pool_settings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Проводка: для sqlite pool-опции не передаются, остаются дефолты SQLAlchemy."""
    db_path = tmp_path / 'pool.sqlite3'
    _patch_db_settings(
        monkeypatch,
        db_backend='sqlite',
        database_url=f'sqlite+aiosqlite:///{db_path}',
        db_pool_size=99,
        db_max_overflow=99,
    )

    engine = db._create_engine()
    try:
        assert isinstance(engine.pool, QueuePool)
        assert engine.pool.size() == 5
        assert getattr(engine.pool, '_max_overflow', None) == 10
    finally:
        await engine.dispose()


def test_real_engine_pool_matches_settings() -> None:
    """Движок приложения (postgres) использует все pool-настройки из Settings."""
    if settings.db_backend != 'postgres':
        pytest.skip('pool-настройки применяются только к postgres')

    pool = db.async_engine.pool

    assert isinstance(pool, QueuePool)
    assert pool.size() == settings.db_pool_size
    assert getattr(pool, '_max_overflow', None) == settings.db_max_overflow
    assert getattr(pool, '_recycle', None) == settings.db_pool_recycle
    assert getattr(pool, '_timeout', None) == settings.db_pool_timeout


def test_real_engine_pool_uses_sqlalchemy_defaults() -> None:
    """Движок приложения (sqlite): дефолты SQLAlchemy, DB_POOL_* не применены."""
    if settings.db_backend != 'sqlite':
        pytest.skip('sqlite-режим не активен')

    pool = db.async_engine.pool

    assert isinstance(pool, QueuePool)
    assert pool.size() == 5
    assert getattr(pool, '_max_overflow', None) == 10
    assert getattr(pool, '_recycle', None) == -1
    assert getattr(pool, '_timeout', None) == 30
