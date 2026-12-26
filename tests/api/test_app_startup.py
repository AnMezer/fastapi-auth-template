"""Тесты сборки приложения: маршруты и lifespan (создание суперпользователя)."""

from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi_fullauth.adapters import SQLAlchemyAdapter
from httpx import ASGITransport, AsyncClient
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


async def test_docs_are_enabled_by_setting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ENABLE_DOCS=True: Swagger UI, ReDoc и openapi.json включены."""
    monkeypatch.setattr(settings, 'enable_docs', True)

    enabled_app = main.create_app()

    assert enabled_app.docs_url == '/docs'
    assert enabled_app.redoc_url == '/redoc'
    assert enabled_app.openapi_url == '/openapi.json'


async def test_docs_are_disabled_by_setting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ENABLE_DOCS=false убирает /docs, /redoc и /openapi.json."""
    monkeypatch.setattr(settings, 'enable_docs', False)

    disabled_app = main.create_app()
    transport = ASGITransport(app=disabled_app)
    async with AsyncClient(transport=transport, base_url='http://test') as client:
        docs = await client.get('/docs')
        redoc = await client.get('/redoc')
        openapi = await client.get('/openapi.json')

    assert disabled_app.docs_url is None
    assert docs.status_code == 404
    assert redoc.status_code == 404
    assert openapi.status_code == 404


async def test_lifespan_disposes_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    """При выходе из lifespan пул соединений закрывается."""
    monkeypatch.setattr(settings, 'create_superuser', False)
    fake_engine = AsyncMock()
    monkeypatch.setattr(main, 'async_engine', fake_engine)

    async with main.lifespan(main.app):
        pass

    fake_engine.dispose.assert_awaited_once()


async def test_lifespan_disposes_engine_on_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """dispose вызывается даже при исключении внутри lifespan."""
    monkeypatch.setattr(settings, 'create_superuser', False)
    fake_engine = AsyncMock()
    monkeypatch.setattr(main, 'async_engine', fake_engine)

    with pytest.raises(RuntimeError):
        async with main.lifespan(main.app):
            raise RuntimeError('boom')

    fake_engine.dispose.assert_awaited_once()
