from pathlib import Path
from typing import Literal

import pytest
from pydantic import ValidationError

from src.core.config import Settings, settings
from src.services import auth as auth_service


def _build(
    *,
    db_backend: Literal['postgres', 'sqlite'] = 'postgres',
    sqlite_db_path: Path = Path('db.sqlite3'),
    postgres_user: str = '',
    postgres_password: str = '',
    postgres_db: str = '',
    postgres_server: str = 'localhost',
    postgres_outer_port: int = 9001,
    redis_enabled: bool = False,
    redis_password: str = '',
    redis_server: str = 'localhost',
    redis_outer_port: int = 9002,
) -> Settings:
    """Создаёт Settings без чтения infra/.env (обязательные поля заданы явно)."""
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        db_backend=db_backend,
        sqlite_db_path=sqlite_db_path,
        postgres_user=postgres_user,
        postgres_password=postgres_password,
        postgres_db=postgres_db,
        postgres_server=postgres_server,
        postgres_outer_port=postgres_outer_port,
        redis_enabled=redis_enabled,
        redis_password=redis_password,
        redis_server=redis_server,
        redis_outer_port=redis_outer_port,
        superuser_email='admin@example.com',
        superuser_login='admin',
        superuser_password='admin',
        secret_key='secret-key-at-least-32-chars-long!!',
        jwt_issuer='test-issuer',
        jwt_audience='test-audience',
    )


def test_postgres_requires_credentials() -> None:
    """DB_BACKEND=postgres без POSTGRES_USER/PASSWORD/DB не проходит валидацию."""
    with pytest.raises(ValidationError, match='POSTGRES_USER'):
        _build(db_backend='postgres')


def test_postgres_builds_database_url() -> None:
    """URL postgres собирается из POSTGRES_* и POSTGRES_OUTER_PORT."""
    config = _build(
        db_backend='postgres',
        postgres_user='auth_user',
        postgres_password='secret',
        postgres_db='auth_db',
    )

    assert config.database_url == (
        'postgresql+asyncpg://auth_user:secret@localhost:9001/auth_db'
    )


def test_database_url_quotes_credentials() -> None:
    """Спецсимволы в пароле кодируются, чтобы URL оставался валидным."""
    config = _build(
        db_backend='postgres',
        postgres_user='auth_user',
        postgres_password='p@ss/word',
        postgres_db='auth_db',
    )

    assert 'p%40ss%2Fword' in config.database_url


def test_sqlite_builds_database_url(tmp_path: Path) -> None:
    """DB_BACKEND=sqlite строит DATABASE_URL из SQLITE_DB_PATH."""
    db_path = tmp_path / 'app.sqlite3'

    config = _build(db_backend='sqlite', sqlite_db_path=db_path)

    assert config.database_url == f'sqlite+aiosqlite:///{db_path.resolve()}'


def test_redis_disabled_gives_no_url() -> None:
    """REDIS_ENABLED=false: redis_url не вычисляется."""
    config = _build(db_backend='sqlite')

    assert config.redis_enabled is False
    assert config.redis_url is None


def test_redis_enabled_builds_url() -> None:
    """REDIS_ENABLED=true: URL собирается из REDIS_* и REDIS_OUTER_PORT."""
    config = _build(
        db_backend='sqlite',
        redis_enabled=True,
        redis_password='secret',
    )

    assert config.redis_url == 'redis://default:secret@localhost:9002/0'


def test_redis_enabled_requires_password() -> None:
    """REDIS_ENABLED=true без REDIS_PASSWORD не проходит валидацию."""
    with pytest.raises(ValidationError, match='REDIS_PASSWORD'):
        _build(db_backend='sqlite', redis_enabled=True)


def test_auth_config_enables_redis_backends(monkeypatch: pytest.MonkeyPatch) -> None:
    """При REDIS_ENABLED=true конфиг FullAuth получает redis-бэкенды."""
    monkeypatch.setattr(settings, 'redis_enabled', True)
    monkeypatch.setattr(settings, 'redis_password', 'secret')
    monkeypatch.setattr(settings, 'redis_server', 'localhost')
    monkeypatch.setattr(settings, 'redis_outer_port', 9002)

    config = auth_service._auth_config()

    assert config.REDIS_URL == 'redis://default:secret@localhost:9002/0'
    assert config.BLACKLIST_BACKEND == 'redis'
    assert config.LOCKOUT_BACKEND == 'redis'
    assert config.RATE_LIMIT_BACKEND == 'redis'


def test_auth_config_keeps_memory_backends(monkeypatch: pytest.MonkeyPatch) -> None:
    """При REDIS_ENABLED=false остаются in-memory бэкенды по умолчанию."""
    monkeypatch.setattr(settings, 'redis_enabled', False)

    config = auth_service._auth_config()

    assert config.BLACKLIST_BACKEND == 'memory'
    assert config.LOCKOUT_BACKEND == 'memory'
    assert config.RATE_LIMIT_BACKEND == 'memory'


def test_db_pool_defaults() -> None:
    """Дефолты пула: size 5, overflow 10, recycle 1800с, timeout 30с."""
    config = _build(db_backend='sqlite')

    assert config.db_pool_size == 5
    assert config.db_max_overflow == 10
    assert config.db_pool_recycle == 1800
    assert config.db_pool_timeout == 30


def test_logging_defaults() -> None:
    """Дефолты логирования: INFO, both, logs/app.log, 10 МБ, 5 файлов."""
    config = _build(db_backend='sqlite')

    assert config.log_level == 'INFO'
    assert config.log_output == 'both'
    assert config.log_file == Path('logs/app.log')
    assert config.log_max_bytes == 10 * 1024 * 1024
    assert config.log_backup_count == 5


def test_enable_docs_default_is_true() -> None:
    """ENABLE_DOCS по умолчанию включён."""
    assert _build(db_backend='sqlite').enable_docs is True


def test_allowed_origins_default_is_empty() -> None:
    """ALLOWED_ORIGINS по умолчанию пуст: CORS выключен."""
    assert _build(db_backend='sqlite').allowed_origins == []


def test_allowed_origins_from_csv_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """CSV в ALLOWED_ORIGINS: пробелы обрезаются, пустые части отбрасываются."""
    monkeypatch.setenv('ALLOWED_ORIGINS', 'http://a.test, https://b.test ,')

    config = _build(db_backend='sqlite')

    assert config.allowed_origins == ['http://a.test', 'https://b.test']


def test_allowed_origins_from_json_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """ALLOWED_ORIGINS принимает и JSON-список."""
    monkeypatch.setenv('ALLOWED_ORIGINS', '["http://a.test", "https://b.test"]')

    config = _build(db_backend='sqlite')

    assert config.allowed_origins == ['http://a.test', 'https://b.test']


def test_allowed_origins_empty_env_disables_cors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Пустое значение ALLOWED_ORIGINS даёт пустой список."""
    monkeypatch.setenv('ALLOWED_ORIGINS', '   ')

    config = _build(db_backend='sqlite')

    assert config.allowed_origins == []


def test_db_pool_settings_read_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ключи DB_POOL_* из окружения попадают в поля Settings."""
    monkeypatch.setenv('DB_POOL_SIZE', '7')
    monkeypatch.setenv('DB_MAX_OVERFLOW', '3')
    monkeypatch.setenv('DB_POOL_RECYCLE', '600')
    monkeypatch.setenv('DB_POOL_TIMEOUT', '15')

    config = _build(db_backend='sqlite')

    assert config.db_pool_size == 7
    assert config.db_max_overflow == 3
    assert config.db_pool_recycle == 600
    assert config.db_pool_timeout == 15


def test_auth_config_passes_jwt_claims(monkeypatch: pytest.MonkeyPatch) -> None:
    """issuer и audience из Settings попадают в конфиг FullAuth."""
    monkeypatch.setattr(settings, 'jwt_issuer', 'my-issuer')
    monkeypatch.setattr(settings, 'jwt_audience', 'my-audience')

    config = auth_service._auth_config()

    assert config.JWT_ISSUER == 'my-issuer'
    assert config.JWT_AUDIENCE == 'my-audience'


def test_real_auth_config_matches_settings() -> None:
    """Реальный конфиг FullAuth в приложении совпадает с текущими Settings."""
    config = auth_service.fullauth.config
    expected_backend = 'redis' if settings.redis_enabled else 'memory'

    issuer = config.JWT_ISSUER
    audience = config.JWT_AUDIENCE
    blacklist = config.BLACKLIST_BACKEND
    lockout = config.LOCKOUT_BACKEND
    rate_limit = config.RATE_LIMIT_BACKEND
    redis_url = config.REDIS_URL

    assert issuer == settings.jwt_issuer
    assert audience == settings.jwt_audience
    assert blacklist == expected_backend
    assert lockout == expected_backend
    assert rate_limit == expected_backend
    assert redis_url == settings.redis_url
