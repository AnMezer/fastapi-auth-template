import importlib
import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Connection, make_url
from sqlalchemy.ext.asyncio import create_async_engine

import src.models
from src.core.base_model import PreBase
from src.core.config import settings

ROOT = Path(__file__).resolve().parents[2]
AUTH_TABLES = {
    'fullauth_roles',
    'fullauth_users',
    'fullauth_refresh_tokens',
    'fullauth_user_roles',
}
TEMP_DB_CREATE = 'CREATE DATABASE migrations_check'
TEMP_DB_DROP = 'DROP DATABASE IF EXISTS migrations_check WITH (FORCE)'


def _run_alembic(
    db_path: Path | None, *args: str, extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Запускает alembic CLI отдельным процессом, по умолчанию на временной SQLite.

    Отдельный процесс нужен и для чистых метаданных: тестовые модели из других
    тестов регистрируются в общем PreBase.metadata и ломали бы alembic check.
    """
    overrides: dict[str, str] = {}
    if db_path is not None:
        overrides |= {'DB_BACKEND': 'sqlite', 'SQLITE_DB_PATH': str(db_path)}
    overrides |= extra_env or {}
    env = os.environ | overrides
    return subprocess.run(  # noqa: S603  # аргументы фиксированные, без ввода
        [sys.executable, '-m', 'alembic', *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _table_names(connection: Connection) -> set[str]:
    """Возвращает множество имён таблиц в соединении SQLAlchemy."""
    return set(inspect(connection).get_table_names())


def _postgres_env(database_url: str) -> dict[str, str]:
    """Переменные окружения Alembic для временной базы в тестовом Postgres."""
    url = make_url(database_url)
    return {
        'DB_BACKEND': 'postgres',
        'POSTGRES_SERVER': url.host or 'localhost',
        'POSTGRES_OUTER_PORT': str(url.port or 5432),
        'POSTGRES_USER': url.username or '',
        'POSTGRES_PASSWORD': url.password or '',
        'POSTGRES_DB': 'migrations_check',
        'REDIS_ENABLED': 'false',
        'CREATE_SUPERUSER': 'false',
    }


def test_upgrade_head_creates_all_tables(tmp_path: Path) -> None:
    """alembic upgrade head создаёт таблицы auth с именами индексов по конвенции."""
    db_path = tmp_path / 'migrations.sqlite3'
    result = _run_alembic(db_path, 'upgrade', 'head')
    assert result.returncode == 0, result.stderr

    engine = create_engine(f'sqlite:///{db_path}')
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        index_names = {
            index['name'] for index in inspector.get_indexes('fullauth_refresh_tokens')
        }
    finally:
        engine.dispose()

    assert AUTH_TABLES.issubset(tables)
    assert {
        'ix_fullauth_refresh_tokens_user_id',
        'ix_fullauth_refresh_tokens_token',
    }.issubset(index_names)


def test_upgrade_head_matches_models(tmp_path: Path) -> None:
    """После upgrade head alembic check не находит расхождений с моделями."""
    db_path = tmp_path / 'migrations.sqlite3'
    upgrade = _run_alembic(db_path, 'upgrade', 'head')
    assert upgrade.returncode == 0, upgrade.stderr

    check = _run_alembic(db_path, 'check')
    assert check.returncode == 0, check.stdout + check.stderr


def test_downgrade_base_drops_auth_tables_and_upgrade_restores(tmp_path: Path) -> None:
    """alembic downgrade base убирает таблицы auth, повторный upgrade их возвращает."""
    db_path = tmp_path / 'migrations.sqlite3'
    upgrade = _run_alembic(db_path, 'upgrade', 'head')
    assert upgrade.returncode == 0, upgrade.stderr

    downgrade = _run_alembic(db_path, 'downgrade', 'base')
    assert downgrade.returncode == 0, downgrade.stdout + downgrade.stderr

    engine = create_engine(f'sqlite:///{db_path}')
    try:
        downgraded_tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()
    assert not AUTH_TABLES & downgraded_tables

    restored = _run_alembic(db_path, 'upgrade', 'head')
    assert restored.returncode == 0, restored.stderr
    engine = create_engine(f'sqlite:///{db_path}')
    try:
        restored_tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()
    assert restored_tables >= AUTH_TABLES


async def test_postgres_migrations_upgrade_check_and_downgrade(
    test_db_url: str,
) -> None:
    """В Postgres миграции создают схему, alembic check чист, downgrade её убирает."""
    if settings.db_backend != 'postgres':
        pytest.skip('миграции на Postgres проверяются только в postgres-режиме')

    admin_engine = create_async_engine(test_db_url, isolation_level='AUTOCOMMIT')
    env = _postgres_env(test_db_url)
    temp_url = make_url(test_db_url).set(database='migrations_check')
    try:
        async with admin_engine.connect() as connection:
            await connection.execute(text(TEMP_DB_DROP))
            await connection.execute(text(TEMP_DB_CREATE))

        upgrade = _run_alembic(None, 'upgrade', 'head', extra_env=env)
        assert upgrade.returncode == 0, upgrade.stdout + upgrade.stderr
        check = _run_alembic(None, 'check', extra_env=env)
        assert check.returncode == 0, check.stdout + check.stderr
        downgrade = _run_alembic(None, 'downgrade', 'base', extra_env=env)
        assert downgrade.returncode == 0, downgrade.stdout + downgrade.stderr

        temp_engine = create_async_engine(
            temp_url.render_as_string(hide_password=False)
        )
        try:
            async with temp_engine.connect() as connection:
                tables = await connection.run_sync(_table_names)
        finally:
            await temp_engine.dispose()

        assert not AUTH_TABLES & tables
    finally:
        async with admin_engine.connect() as connection:
            await connection.execute(text(TEMP_DB_DROP))
        await admin_engine.dispose()


def test_offline_migrations_accept_percent_encoded_password() -> None:
    """URL с %XX из quote() не ломает alembic: offline-режим рендерит SQL."""
    result = _run_alembic(
        None,
        'upgrade',
        'head',
        '--sql',
        extra_env={
            'DB_BACKEND': 'postgres',
            'POSTGRES_SERVER': 'localhost',
            'POSTGRES_OUTER_PORT': '5432',
            'POSTGRES_USER': 'user',
            'POSTGRES_PASSWORD': 'p@ss!word',
            'POSTGRES_DB': 'app',
            'REDIS_ENABLED': 'false',
        },
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert 'CREATE TABLE fullauth_users' in result.stdout


def test_all_model_classes_are_exported_from_models_package() -> None:
    """Каждая модель из src/models/*.py экспортирована в src.models.__all__."""
    declared: set[str] = set()
    models_dir = ROOT / 'src' / 'models'
    for path in sorted(models_dir.glob('*.py')):
        if path.name == '__init__.py':
            continue
        module = importlib.import_module(f'src.models.{path.stem}')
        for name, obj in vars(module).items():
            if (
                isinstance(obj, type)
                and obj.__module__ == module.__name__
                and issubclass(obj, PreBase)
                and not getattr(obj, '__abstract__', False)
            ):
                declared.add(name)

    assert declared
    assert declared <= set(src.models.__all__)


def test_models_metadata_contains_auth_tables() -> None:
    """Импорт src.models регистрирует таблицы auth в PreBase.metadata."""
    assert set(PreBase.metadata.tables) >= AUTH_TABLES
