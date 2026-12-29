from pathlib import Path
from typing import Literal

import pytest
from pydantic import ValidationError

from src.core.config import DEMO_SECRET_KEY, PROJECT_ROOT, Settings, settings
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
    create_superuser: bool = False,
    superuser_email: str | None = None,
    superuser_password: str | None = None,
    api_prefix: str = '/api/v1',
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
        create_superuser=create_superuser,
        superuser_email=superuser_email,
        superuser_password=superuser_password,
        api_prefix=api_prefix,
        secret_key='secret-key-at-least-32-chars-long!!',
        jwt_issuer='test-issuer',
        jwt_audience='test-audience',
    )


def test_postgres_requires_credentials() -> None:
    """DB_BACKEND=postgres без POSTGRES_USER/PASSWORD/DB не проходит валидацию."""
    with pytest.raises(ValidationError, match='POSTGRES_USER'):
        _build(db_backend='postgres')


def test_superuser_login_field_removed() -> None:
    """Мёртвое поле SUPERUSER_LOGIN удалено из Settings."""
    assert 'superuser_login' not in Settings.model_fields


def test_superuser_fields_optional_when_disabled() -> None:
    """При CREATE_SUPERUSER=False поля суперпользователя можно не задавать."""
    config = _build(db_backend='sqlite')

    assert config.create_superuser is False
    assert config.superuser_email is None
    assert config.superuser_password is None


def test_superuser_fields_required_when_enabled() -> None:
    """При CREATE_SUPERUSER=True без SUPERUSER_EMAIL/PASSWORD ошибка валидации."""
    with pytest.raises(ValidationError, match='SUPERUSER_EMAIL'):
        _build(db_backend='sqlite', create_superuser=True)
    with pytest.raises(ValidationError, match='SUPERUSER_PASSWORD'):
        _build(
            db_backend='sqlite',
            create_superuser=True,
            superuser_email='admin@example.com',
        )


def test_superuser_fields_accepted_when_enabled() -> None:
    """При CREATE_SUPERUSER=True заполненные поля проходят валидацию."""
    config = _build(
        db_backend='sqlite',
        create_superuser=True,
        superuser_email='admin@example.com',
        superuser_password='admin',
    )

    assert config.superuser_email == 'admin@example.com'
    assert config.superuser_password == 'admin'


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


def test_sqlite_relative_path_resolves_from_project_root() -> None:
    """Относительный SQLITE_DB_PATH считается от корня репозитория, а не от cwd."""
    config = _build(db_backend='sqlite', sqlite_db_path=Path('db.sqlite3'))

    expected = (PROJECT_ROOT / 'db.sqlite3').resolve()
    assert config.database_url == f'sqlite+aiosqlite:///{expected}'


def test_demo_secret_key_matches_env_example() -> None:
    """DEMO_SECRET_KEY совпадает с SECRET_KEY из infra/.env.example."""
    example = (PROJECT_ROOT / 'infra' / '.env.example').read_text(encoding='utf-8')

    assert f"SECRET_KEY='{DEMO_SECRET_KEY}'" in example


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


def test_password_complexity_env_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """PASSWORD_REQUIRE_* читаются из окружения и попадают в валидатор."""
    env_to_attr = {
        'PASSWORD_REQUIRE_UPPERCASE': 'password_require_uppercase',
        'PASSWORD_REQUIRE_LOWERCASE': 'password_require_lowercase',
        'PASSWORD_REQUIRE_DIGIT': 'password_require_digit',
        'PASSWORD_REQUIRE_SPECIAL': 'password_require_special',
    }
    for env_name, attr_name in env_to_attr.items():
        monkeypatch.setenv(env_name, 'true')
        monkeypatch.setattr(settings, attr_name, True)
    config = _build(db_backend='sqlite')
    validator = auth_service._password_validator(auth_service._auth_config())

    assert config.password_require_uppercase is True
    assert config.password_require_lowercase is True
    assert config.password_require_digit is True
    assert config.password_require_special is True
    assert validator.require_uppercase is True
    assert validator.require_lowercase is True
    assert validator.require_digit is True
    assert validator.require_special is True


def test_settings_defaults_snapshot() -> None:
    """Дефолты настроек зафиксированы одним снимком."""
    config = _build(db_backend='sqlite')

    assert {
        'create_superuser': config.create_superuser,
        'enable_docs': config.enable_docs,
        'api_prefix': config.api_prefix,
        'allowed_origins': config.allowed_origins,
        'db_pool_size': config.db_pool_size,
        'db_max_overflow': config.db_max_overflow,
        'db_pool_recycle': config.db_pool_recycle,
        'db_pool_timeout': config.db_pool_timeout,
        'log_level': config.log_level,
        'log_output': config.log_output,
        'log_file': config.log_file,
        'log_max_bytes': config.log_max_bytes,
        'log_backup_count': config.log_backup_count,
        'access_token_expire_minutes': config.access_token_expire_minutes,
        'refresh_token_expire_days': config.refresh_token_expire_days,
        'jwt_leeway_seconds': config.jwt_leeway_seconds,
        'password_min_length': config.password_min_length,
        'password_require_uppercase': config.password_require_uppercase,
        'password_require_lowercase': config.password_require_lowercase,
        'password_require_digit': config.password_require_digit,
        'password_require_special': config.password_require_special,
    } == {
        'create_superuser': False,
        'enable_docs': True,
        'api_prefix': '/api/v1',
        'allowed_origins': [],
        'db_pool_size': 5,
        'db_max_overflow': 10,
        'db_pool_recycle': 1800,
        'db_pool_timeout': 30,
        'log_level': 'INFO',
        'log_output': 'both',
        'log_file': Path('logs/app.log'),
        'log_max_bytes': 10 * 1024 * 1024,
        'log_backup_count': 5,
        'access_token_expire_minutes': 30,
        'refresh_token_expire_days': 30,
        'jwt_leeway_seconds': 30,
        'password_min_length': 8,
        'password_require_uppercase': False,
        'password_require_lowercase': False,
        'password_require_digit': False,
        'password_require_special': False,
    }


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


@pytest.mark.parametrize(
    'origin',
    (
        '*',
        'http://a.test/path',
        'http://a.test/',
        'ftp://a.test',
        'a.test',
        'null',
        'http://a.test?x=1',
        'http://u:p@a.test',
        'http://a.test:notaport',
    ),
    ids=repr,
)
def test_allowed_origins_rejects_invalid_values(
    monkeypatch: pytest.MonkeyPatch, origin: str
) -> None:
    """ALLOWED_ORIGINS: '*', путь, чужая схема, порт и мусор отклоняются на старте."""
    monkeypatch.setenv('ALLOWED_ORIGINS', origin)

    with pytest.raises(ValidationError, match='ALLOWED_ORIGINS'):
        _build(db_backend='sqlite')


def test_allowed_origin_with_port_is_accepted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Origin с портом вида http://host:port проходит валидацию."""
    monkeypatch.setenv('ALLOWED_ORIGINS', 'http://localhost:3000')

    assert _build(db_backend='sqlite').allowed_origins == ['http://localhost:3000']


@pytest.mark.parametrize('prefix', ('api/v1', '/api/v1/', '', '/', '/api v1'), ids=repr)
def test_api_prefix_rejects_invalid_values(prefix: str) -> None:
    """API_PREFIX без ведущего /, с завершающим / или пробелом отклоняется."""
    with pytest.raises(ValidationError, match='API_PREFIX'):
        _build(db_backend='sqlite', api_prefix=prefix)


def test_api_prefix_accepts_valid_value() -> None:
    """Корректный API_PREFIX сохраняется как есть."""
    assert _build(db_backend='sqlite', api_prefix='/v2').api_prefix == '/v2'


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


def test_token_settings_read_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Сроки токенов, leeway и минимальная длина пароля читаются из env."""
    monkeypatch.setenv('ACCESS_TOKEN_EXPIRE_MINUTES', '12')
    monkeypatch.setenv('REFRESH_TOKEN_EXPIRE_DAYS', '7')
    monkeypatch.setenv('JWT_LEEWAY_SECONDS', '5')
    monkeypatch.setenv('PASSWORD_MIN_LENGTH', '12')

    config = _build(db_backend='sqlite')

    assert config.access_token_expire_minutes == 12
    assert config.refresh_token_expire_days == 7
    assert config.jwt_leeway_seconds == 5
    assert config.password_min_length == 12


@pytest.mark.parametrize(
    ('env_name', 'value'),
    (
        ('ACCESS_TOKEN_EXPIRE_MINUTES', '0'),
        ('REFRESH_TOKEN_EXPIRE_DAYS', '0'),
        ('JWT_LEEWAY_SECONDS', '-1'),
        ('PASSWORD_MIN_LENGTH', '0'),
    ),
    ids=('access', 'refresh', 'leeway', 'password'),
)
def test_token_settings_reject_invalid_values(
    monkeypatch: pytest.MonkeyPatch, env_name: str, value: str
) -> None:
    """Нулевые сроки и отрицательные значения отклоняются валидацией."""
    monkeypatch.setenv(env_name, value)

    with pytest.raises(ValidationError, match=env_name.lower()):
        _build(db_backend='sqlite')


def test_jwt_leeway_zero_is_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    """JWT_LEEWAY_SECONDS=0 допустим: проверка без временного допуска."""
    monkeypatch.setenv('JWT_LEEWAY_SECONDS', '0')

    assert _build(db_backend='sqlite').jwt_leeway_seconds == 0


@pytest.mark.parametrize('redis_enabled', (False, True), ids=('memory', 'redis'))
def test_auth_config_passes_token_settings(
    monkeypatch: pytest.MonkeyPatch, redis_enabled: bool
) -> None:
    """Сроки токенов, leeway и минимальная длина пароля попадают в FullAuthConfig."""
    monkeypatch.setattr(settings, 'redis_enabled', redis_enabled)
    monkeypatch.setattr(settings, 'redis_password', 'secret')
    monkeypatch.setattr(settings, 'access_token_expire_minutes', 5)
    monkeypatch.setattr(settings, 'refresh_token_expire_days', 7)
    monkeypatch.setattr(settings, 'jwt_leeway_seconds', 10)
    monkeypatch.setattr(settings, 'password_min_length', 12)

    config = auth_service._auth_config()

    assert config.ACCESS_TOKEN_EXPIRE_MINUTES == 5
    assert config.REFRESH_TOKEN_EXPIRE_DAYS == 7
    assert config.JWT_LEEWAY_SECONDS == 10
    assert config.PASSWORD_MIN_LENGTH == 12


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
    access_expire = config.ACCESS_TOKEN_EXPIRE_MINUTES
    refresh_expire = config.REFRESH_TOKEN_EXPIRE_DAYS
    leeway = config.JWT_LEEWAY_SECONDS
    password_min = config.PASSWORD_MIN_LENGTH

    assert issuer == settings.jwt_issuer
    assert audience == settings.jwt_audience
    assert blacklist == expected_backend
    assert lockout == expected_backend
    assert rate_limit == expected_backend
    assert redis_url == settings.redis_url
    assert access_expire == settings.access_token_expire_minutes
    assert refresh_expire == settings.refresh_token_expire_days
    assert leeway == settings.jwt_leeway_seconds
    assert password_min == settings.password_min_length
