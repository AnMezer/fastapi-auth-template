import json
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import quote

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# Путь к .env считается от файла: запуск не из корня репозитория не ломает настройки.
ENV_FILE = Path(__file__).resolve().parents[2] / 'infra' / '.env'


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
    superuser_email: str
    superuser_login: str
    superuser_password: str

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

    @model_validator(mode='after')
    def _check_backend_settings(self) -> Self:
        """Проверяет параметры postgres и Redis, когда эти backend'ы включены."""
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
        return self

    @property
    def database_url(self) -> str:
        """URL БД: вычисляется из DB_BACKEND и параметров postgres или sqlite."""
        if self.db_backend == 'sqlite':
            return f'sqlite+aiosqlite:///{self.sqlite_db_path.resolve()}'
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
