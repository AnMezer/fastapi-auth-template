from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from src.core.config import DEMO_SECRET_KEY, settings
from src.core.db import async_engine
from src.core.health import close_redis
from src.core.logging import get_logger
from src.services.auth import adapter, fullauth
from src.services.system import ensure_superuser

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """Старт: суперпользователь по настройкам; выход: закрытие fullauth и пула БД."""
    if settings.secret_key == DEMO_SECRET_KEY:
        logger.warning(
            'SECRET_KEY совпадает с демо-значением из infra/.env.example; '
            'для прода сгенерируйте свой ключ (uv run fullauth secret)',
            extra={'event': 'config.demo_secret_key'},
        )
    if (
        settings.create_superuser
        and settings.superuser_email
        and settings.superuser_password
    ):
        await ensure_superuser(
            adapter,
            email=settings.superuser_email,
            password=settings.superuser_password,
        )

    try:
        yield
    finally:
        await fullauth.aclose()
        await close_redis()
        await async_engine.dispose()
