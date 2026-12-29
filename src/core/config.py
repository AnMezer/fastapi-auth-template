import json
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import quote, urlsplit

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# Пути считаются от корня репозитория: запуск не из корня не ломает настройки и БД.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = PROJECT_ROOT / 'infra' / '.env'
# Демо-значение из infra/.env.example: при старте с ним пишем предупреждение.
DEMO_SECRET_KEY = 'your-super-secret-key-at-least-32-chars'  # noqa: S105


class Settings(BaseSettings):
    """Настройки приложения"""

    """Общие настройки приложения"""
    title: str = 'FastAPI Auth Template'
    version: str = '0.1.0'
    description: str = 'Auth template for FastAPI projects'
    # Документация API: /docs, /redoc, /openapi.json
    enable_docs: bool = True
    # Префикс версии API для бизнес-ручек (health остаётся в корне)
    api_prefix: str = '/api/v1'
    # CORS: разрешённые origin через запятую или JSON-списком; пусто = выключен
    allowed_origins: Annotated[list[str], NoDecode] = []

    # Настройки суперюзера
    create_superuser: bool = False
    superuser_email: str | None = None
    superuser_password: str | None = None

    # Выбор БД: postgres (параметры POSTGRES_*) или sqlite (файл SQLITE_DB_PATH)
    db_backend: Literal['postgres', 'sqlite'] = 'postgres'
    sqlite_db_path: Path = Path('db.sqlite3')

    # PostgreSQL: нужны при DB_BACKEND=postgres
    postgres_server: str = 'localhost'
    postgres_outer_port: int = 5432
    postgres_user: str = ''
    postgres_password: str = ''
    postgres_db: str = ''

    # Пул соединений SQLAlchemy (применяется только при DB_BACKEND=postgres)
    db_pool_size: int = 5
    db_max_overflow: int = 10
    db_pool_recycle: int = 1800
    db_pool_timeout: int = 30

    # Redis-бэкенды fastapi_fullauth: blacklist, lockout, rate-limit
    redis_enabled: bool = False
    redis_server: str = 'localhost'
    redis_outer_port: int = 6379
    redis_password: str = ''

    # Настройки авторизации
    secret_key: str
    jwt_issuer: str
    jwt_audience: str
    # Сроки токенов и политика паролей (передаются в FullAuthConfig)
    access_token_expire_minutes: int = Field(default=30, ge=1)
    refresh_token_expire_days: int = Field(default=30, ge=1)
    jwt_leeway_seconds: int = Field(default=30, ge=0)
    password_min_length: int = Field(default=8, ge=1)
    password_require_uppercase: bool = False
    password_require_lowercase: bool = False
    password_require_digit: bool = False
    password_require_special: bool = False

    # Настройки логирования
    log_level: Literal['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'] = 'INFO'
    log_output: Literal['console', 'file', 'both'] = 'both'
    log_file: Path = Path('logs/app.log')
    # Ротация файла логов: 10 МБ на файл, 5 архивных копий.
    log_max_bytes: int = 10 * 1024 * 1024
    log_backup_count: int = 5

    model_config = SettingsConfigDict(
        env_file=ENV_FILE, extra='ignore', case_sensitive=False
    )

    @field_validator('allowed_origins', mode='before')
    @classmethod
    def _parse_allowed_origins(cls, value: object) -> object:
        """Принимает ALLOWED_ORIGINS строкой через запятую или JSON-списком."""
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return []
            if text.startswith('['):
                return json.loads(text)
            return [part.strip() for part in text.split(',') if part.strip()]
        return value

    @field_validator('allowed_origins')
    @classmethod
    def _validate_allowed_origins(cls, value: list[str]) -> list[str]:
        """Проверяет, что каждый origin - http(s)://host[:port] без '*' и пути."""
        for origin in value:
            parsed = urlsplit(origin)
            if (
                '*' in origin
                or parsed.scheme not in ('http', 'https')
                or not parsed.netloc
                or parsed.path
                or parsed.query
                or parsed.fragment
                or parsed.username is not None
                or parsed.password is not None
            ):
                raise ValueError(
                    f'ALLOWED_ORIGINS: {origin!r} не origin вида http://host[:port]'
                )
            try:
                _ = parsed.port
            except ValueError as exc:
                raise ValueError(
                    f'ALLOWED_ORIGINS: {origin!r} содержит неверный порт'
                ) from exc
        return value

    @field_validator('api_prefix')
    @classmethod
    def _validate_api_prefix(cls, value: str) -> str:
        """API_PREFIX начинается с /, не заканчивается на / и без пробелов."""
        if (
            not value.startswith('/')
            or value.endswith('/')
            or any(char.isspace() for char in value)
        ):
            raise ValueError('API_PREFIX должен начинаться с / и не заканчиваться на /')
        return value

    @model_validator(mode='after')
    def _check_backend_settings(self) -> Self:
        """Проверяет параметры postgres, Redis и суперюзера, когда они включены."""
        if self.db_backend == 'postgres':
            required = {
                'POSTGRES_USER': self.postgres_user,
                'POSTGRES_PASSWORD': self.postgres_password,
                'POSTGRES_DB': self.postgres_db,
            }
            missing = [name for name, value in required.items() if not value]
            if missing:
                raise ValueError(
                    f'При DB_BACKEND=postgres не заданы: {", ".join(missing)}'
                )
        if self.redis_enabled and not self.redis_password:
            raise ValueError('REDIS_PASSWORD обязателен при REDIS_ENABLED=true')
        if self.create_superuser:
            required_superuser = {
                'SUPERUSER_EMAIL': self.superuser_email,
                'SUPERUSER_PASSWORD': self.superuser_password,
            }
            missing_superuser = [
                name for name, value in required_superuser.items() if not value
            ]
            if missing_superuser:
                raise ValueError(
                    'При CREATE_SUPERUSER=true не заданы: '
                    f'{", ".join(missing_superuser)}'
                )
        return self

    @property
    def database_url(self) -> str:
        """URL БД: вычисляется из DB_BACKEND и параметров postgres или sqlite."""
        if self.db_backend == 'sqlite':
            path = self.sqlite_db_path
            if not path.is_absolute():
                path = PROJECT_ROOT / path
            return f'sqlite+aiosqlite:///{path.resolve()}'
        return (
            f'postgresql+asyncpg://{quote(self.postgres_user, safe="")}:'
            f'{quote(self.postgres_password, safe="")}@{self.postgres_server}:'
            f'{self.postgres_outer_port}/{self.postgres_db}'
        )

    @property
    def redis_url(self) -> str | None:
        """URL Redis при включённых redis-бэкендах, иначе None."""
        if not self.redis_enabled:
            return None
        return (
            f'redis://default:{quote(self.redis_password, safe="")}'
            f'@{self.redis_server}:{self.redis_outer_port}/0'
        )


settings = Settings()  # type: ignore[call-arg]  # поля приходят из env
