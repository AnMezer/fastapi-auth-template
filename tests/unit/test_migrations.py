import importlib
import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect

import src.models
from src.core.base_model import PreBase

ROOT = Path(__file__).resolve().parents[2]
AUTH_TABLES = {
    'fullauth_roles',
    'fullauth_users',
    'fullauth_refresh_tokens',
    'fullauth_user_roles',
}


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
