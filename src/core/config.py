from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Настройки приложения"""

    """Общие настройки приложения"""
    title: str = 'Default title'
    version: str = '0.1.0'
    description: str = 'Auth template for FastAPI projects'

    #Настройки суперюзера
    create_superuser: bool = False
    superuser_email: str
    superuser_login: str
    superuser_password: str


    # Настройки подключения к БД
    postgres_user: str
    postgres_password: str
    postgres_db: str
    postgres_server: str
    postgres_outer_port: int
    database_url: str

    #Настройки авторизации
    secret_key: str

    # Настройки логирования
    log_level: Literal['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'] = 'INFO'
    log_output: Literal['console', 'file', 'both'] = 'both'
    log_file: Path = Path('logs/app.log')
    # Ротация файла логов: 10 МБ на файл, 5 архивных копий.
    log_max_bytes: int = 10 * 1024 * 1024
    log_backup_count: int = 5

    model_config = SettingsConfigDict(
        env_file='infra/.env', extra='ignore', case_sensitive=False
    )

settings = Settings()  # type: ignore[call-arg]  # поля приходят из env
