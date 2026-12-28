import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect

ROOT = Path(__file__).resolve().parents[2]
AUTH_TABLES = {
    'fullauth_roles',
    'fullauth_users',
    'fullauth_refresh_tokens',
    'fullauth_user_roles',
}


def _run_alembic(db_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Запускает alembic CLI отдельным процессом на временной SQLite.

    Отдельный процесс нужен и для чистых метаданных: тестовые модели из других
    тестов регистрируются в общем PreBase.metadata и ломали бы alembic check.
    """
    env = os.environ | {'DB_BACKEND': 'sqlite', 'SQLITE_DB_PATH': str(db_path)}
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
