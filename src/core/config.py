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

    model_config = SettingsConfigDict(
        env_file='infra/.env', extra='ignore', case_sensitive=False
    )

settings = Settings()
