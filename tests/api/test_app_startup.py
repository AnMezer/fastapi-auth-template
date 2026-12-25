"""Тесты сборки приложения: маршруты и lifespan (создание суперпользователя)."""

import pytest
from fastapi import FastAPI
from fastapi_fullauth.adapters import SQLAlchemyAdapter
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src import main
from src.core.config import settings
from src.models.user import User
from tests.data.users import SUPERUSER


async def test_only_auth_router_is_mounted(app: FastAPI) -> None:
    """В приложение подключён только роутер auth."""
    paths = app.openapi()['paths']

    assert '/api/v1/auth/login' in paths
    assert '/api/v1/auth/register' in paths
    assert '/api/v1/auth/refresh' in paths
    assert '/api/v1/auth/logout' in paths
    assert not any(
        'profile' in path or 'admin' in path for path in paths
    )


async def test_lifespan_creates_superuser(
    monkeypatch: pytest.MonkeyPatch,
    app: FastAPI,
    adapter: SQLAlchemyAdapter,
) -> None:
    """При CREATE_SUPERUSER=True lifespan создаёт суперпользователя."""
    monkeypatch.setattr(settings, 'create_superuser', True)
    monkeypatch.setattr(settings, 'superuser_email', SUPERUSER.email)
    monkeypatch.setattr(settings, 'superuser_password', SUPERUSER.password)

    async with main.lifespan(main.app):
        pass

    created = await adapter.get_user_by_email(SUPERUSER.email)
    assert created is not None
    assert created.is_superuser is True
    assert created.is_verified is True


async def test_lifespan_skips_existing_superuser(
    monkeypatch: pytest.MonkeyPatch,
    app: FastAPI,
    db_session: AsyncSession,
) -> None:
    """Повторный запуск lifespan не падает и не создаёт дубликат."""
    monkeypatch.setattr(settings, 'create_superuser', True)
    monkeypatch.setattr(settings, 'superuser_email', SUPERUSER.email)
    monkeypatch.setattr(settings, 'superuser_password', SUPERUSER.password)

    async with main.lifespan(main.app):
        pass
    async with main.lifespan(main.app):
        pass

    users_count = await db_session.scalar(select(func.count()).select_from(User))
    assert users_count == 1


async def test_lifespan_skips_superuser_when_disabled(
    monkeypatch: pytest.MonkeyPatch,
    app: FastAPI,
    db_session: AsyncSession,
) -> None:
    """При CREATE_SUPERUSER=False lifespan никого не создаёт."""
    monkeypatch.setattr(settings, 'create_superuser', False)

    async with main.lifespan(main.app):
        pass

    users_count = await db_session.scalar(select(func.count()).select_from(User))
    assert users_count == 0
