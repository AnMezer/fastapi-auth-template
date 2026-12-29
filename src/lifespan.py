from collections.abc import AsyncGenerator, Awaitable
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI

from src.core.config import DEMO_SECRET_KEY, settings
from src.core.db import async_engine
from src.core.health import close_redis
from src.core.logging import get_logger
from src.services.auth import adapter, fullauth
from src.services.system import ensure_superuser

logger = get_logger(__name__)


def _log_unused_services() -> None:
    """Пишет в лог опциональные сервисы, которые не задействованы настройками."""
    if not settings.redis_enabled:
        logger.info(
            'Сервис Redis не задействован',
            extra={'event': 'config.service_unused', 'service': 'redis'},
        )
    if not settings.allowed_origins:
        logger.info(
            'Сервис CORS не задействован',
            extra={'event': 'config.service_unused', 'service': 'cors'},
        )
    if not settings.create_superuser:
        logger.info(
            'Сервис создания суперпользователя не задействован',
            extra={'event': 'config.service_unused', 'service': 'superuser'},
        )
    if not settings.enable_docs:
        logger.info(
            'Сервис документации API не задействован',
            extra={'event': 'config.service_unused', 'service': 'docs'},
        )


async def _close_resource(name: str, awaitable: Awaitable[Any]) -> None:
    """Закрывает ресурс, не прерывая shutdown при ошибке."""
    try:
        await awaitable
    except Exception:
        logger.exception(
            'Не удалось закрыть ресурс',
            extra={'event': 'shutdown.close_failed', 'resource': name},
        )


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
    logger.info('Приложение запущено', extra={'event': 'app.started'})
    _log_unused_services()

    try:
        yield
    finally:
        await _close_resource('fullauth', fullauth.aclose())
        await _close_resource('redis', close_redis())
        await _close_resource('async_engine', async_engine.dispose())
