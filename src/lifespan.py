from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from src.core.config import settings
from src.core.db import async_engine
from src.services.auth import adapter, fullauth
from src.services.system import ensure_superuser


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Старт: суперпользователь по настройкам; выход: закрытие fullauth и пула БД."""
    if settings.create_superuser:
        await ensure_superuser(
            adapter,
            email=settings.superuser_email,
            password=settings.superuser_password,
        )

    try:
        yield
    finally:
        await fullauth.aclose()
        await async_engine.dispose()
