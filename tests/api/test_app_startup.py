"""Тесты сборки приложения: маршруты и lifespan (создание суперпользователя)."""

from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi_fullauth.adapters import SQLAlchemyAdapter
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src import lifespan as lifespan_module
from src import main
from src.core.config import DEMO_SECRET_KEY, settings
from src.core.logging import configure_logging
from src.models.user import User
from tests.data.users import SUPERUSER

EXPECTED_PATHS = {
    '/api/v1/auth/login',
    '/api/v1/auth/register',
    '/api/v1/auth/refresh',
    '/api/v1/auth/logout',
    '/api/v1/users/me',
    '/api/v1/users/all',
    '/api/v1/users/{user_id}',
    '/api/v1/users/me/change-password',
    '/health',
}
FORBIDDEN_LIBRARY_PREFIXES = (
    'profile',
    'verify',
    'admin',
    'sessions',
    'mfa',
    'oauth',
    'passkey',
)


@pytest.fixture
def isolated_lifespan(monkeypatch: pytest.MonkeyPatch) -> None:
    """Заменяет движок и fullauth заглушками: тесты не трогают реальные ресурсы."""
    monkeypatch.setattr(lifespan_module, 'async_engine', AsyncMock())
    monkeypatch.setattr(lifespan_module, 'fullauth', AsyncMock())


async def test_expected_routers_are_mounted(app: FastAPI) -> None:
    """Подключены роутеры auth, users и health; остальные роутеры библиотеки - нет."""
    paths = set(app.openapi()['paths'])

    assert paths >= EXPECTED_PATHS
    assert not any(
        f'/{prefix}' in path for path in paths for prefix in FORBIDDEN_LIBRARY_PREFIXES
    )


async def test_app_metadata_from_settings() -> None:
    """FastAPI получает title/version/description из Settings."""
    app = main.create_app()

    assert app.title == settings.title
    assert app.version == settings.version
    assert app.description == settings.description


async def test_lifespan_creates_superuser(
    monkeypatch: pytest.MonkeyPatch,
    app: FastAPI,
    adapter: SQLAlchemyAdapter,
    isolated_lifespan: None,
) -> None:
    """При CREATE_SUPERUSER=True lifespan создаёт суперпользователя."""
    monkeypatch.setattr(settings, 'create_superuser', True)
    monkeypatch.setattr(settings, 'superuser_email', SUPERUSER.email)
    monkeypatch.setattr(settings, 'superuser_password', SUPERUSER.password)

    async with lifespan_module.lifespan(main.app):
        pass

    created = await adapter.get_user_by_email(SUPERUSER.email)
    assert created is not None
    assert created.is_superuser is True
    assert created.is_verified is True


async def test_lifespan_skips_existing_superuser(
    monkeypatch: pytest.MonkeyPatch,
    app: FastAPI,
    db_session: AsyncSession,
    isolated_lifespan: None,
) -> None:
    """Повторный запуск lifespan не падает и не создаёт дубликат."""
    monkeypatch.setattr(settings, 'create_superuser', True)
    monkeypatch.setattr(settings, 'superuser_email', SUPERUSER.email)
    monkeypatch.setattr(settings, 'superuser_password', SUPERUSER.password)

    async with lifespan_module.lifespan(main.app):
        pass
    async with lifespan_module.lifespan(main.app):
        pass

    users_count = await db_session.scalar(select(func.count()).select_from(User))
    assert users_count == 1


async def test_lifespan_skips_superuser_when_disabled(
    monkeypatch: pytest.MonkeyPatch,
    app: FastAPI,
    db_session: AsyncSession,
    isolated_lifespan: None,
) -> None:
    """При CREATE_SUPERUSER=False lifespan никого не создаёт."""
    monkeypatch.setattr(settings, 'create_superuser', False)

    async with lifespan_module.lifespan(main.app):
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
    monkeypatch.setattr(lifespan_module, 'async_engine', fake_engine)
    monkeypatch.setattr(lifespan_module, 'fullauth', AsyncMock())

    async with lifespan_module.lifespan(main.app):
        pass

    fake_engine.dispose.assert_awaited_once()


async def test_lifespan_disposes_engine_on_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """dispose вызывается даже при исключении внутри lifespan."""
    monkeypatch.setattr(settings, 'create_superuser', False)
    fake_engine = AsyncMock()
    monkeypatch.setattr(lifespan_module, 'async_engine', fake_engine)
    monkeypatch.setattr(lifespan_module, 'fullauth', AsyncMock())

    with pytest.raises(RuntimeError):
        async with lifespan_module.lifespan(main.app):
            raise RuntimeError('boom')

    fake_engine.dispose.assert_awaited_once()


async def test_lifespan_closes_fullauth(monkeypatch: pytest.MonkeyPatch) -> None:
    """При выходе из lifespan закрываются ресурсы fullauth (Redis-пулы)."""
    monkeypatch.setattr(settings, 'create_superuser', False)
    fake_fullauth = AsyncMock()
    monkeypatch.setattr(lifespan_module, 'async_engine', AsyncMock())
    monkeypatch.setattr(lifespan_module, 'fullauth', fake_fullauth)

    async with lifespan_module.lifespan(main.app):
        pass

    fake_fullauth.aclose.assert_awaited_once()


async def test_lifespan_closes_health_redis(monkeypatch: pytest.MonkeyPatch) -> None:
    """При выходе из lifespan закрывается переиспользуемый клиент Redis health-check."""
    monkeypatch.setattr(settings, 'create_superuser', False)
    monkeypatch.setattr(lifespan_module, 'async_engine', AsyncMock())
    monkeypatch.setattr(lifespan_module, 'fullauth', AsyncMock())
    fake_close = AsyncMock()
    monkeypatch.setattr(lifespan_module, 'close_redis', fake_close)

    async with lifespan_module.lifespan(main.app):
        pass

    fake_close.assert_awaited_once()


async def test_lifespan_continues_closing_after_aclose_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Ошибка fullauth.aclose не мешает закрыть Redis и пул БД."""
    monkeypatch.setattr(settings, 'create_superuser', False)
    fake_fullauth = AsyncMock()
    fake_fullauth.aclose.side_effect = RuntimeError('aclose failed')
    fake_close_redis = AsyncMock()
    fake_engine = AsyncMock()
    monkeypatch.setattr(lifespan_module, 'fullauth', fake_fullauth)
    monkeypatch.setattr(lifespan_module, 'close_redis', fake_close_redis)
    monkeypatch.setattr(lifespan_module, 'async_engine', fake_engine)
    configure_logging(level='INFO', output='console')

    async with lifespan_module.lifespan(main.app):
        pass

    fake_close_redis.assert_awaited_once()
    fake_engine.dispose.assert_awaited_once()
    output = capsys.readouterr().out
    assert 'shutdown.close_failed' in output
    assert 'Traceback (most recent call last)' in output


async def test_lifespan_logs_unused_services(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    isolated_lifespan: None,
) -> None:
    """При выключенных возможностях старт пишет единые уведомления."""
    monkeypatch.setattr(settings, 'redis_enabled', False)
    monkeypatch.setattr(settings, 'allowed_origins', [])
    monkeypatch.setattr(settings, 'create_superuser', False)
    monkeypatch.setattr(settings, 'enable_docs', False)
    monkeypatch.setattr(
        settings, 'secret_key', 'custom-secret-key-at-least-32-chars-long'
    )
    configure_logging(level='INFO', output='console')

    async with lifespan_module.lifespan(main.app):
        pass

    output = capsys.readouterr().out
    assert 'app.started' in output
    for message in (
        'Сервис Redis не задействован',
        'Сервис CORS не задействован',
        'Сервис создания суперпользователя не задействован',
        'Сервис документации API не задействован',
    ):
        assert message in output
    assert output.count('config.service_unused') == 4


async def test_lifespan_warns_on_demo_secret_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Старт с демо-SECRET_KEY пишет предупреждение config.demo_secret_key."""
    monkeypatch.setattr(settings, 'secret_key', DEMO_SECRET_KEY)
    monkeypatch.setattr(settings, 'create_superuser', False)
    monkeypatch.setattr(lifespan_module, 'async_engine', AsyncMock())
    monkeypatch.setattr(lifespan_module, 'fullauth', AsyncMock())
    configure_logging(level='WARNING', output='console')

    async with lifespan_module.lifespan(main.app):
        pass

    assert 'config.demo_secret_key' in capsys.readouterr().out


async def test_lifespan_does_not_warn_on_custom_secret_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Свой SECRET_KEY не даёт предупреждения config.demo_secret_key."""
    monkeypatch.setattr(
        settings, 'secret_key', 'custom-secret-key-at-least-32-chars-long'
    )
    monkeypatch.setattr(settings, 'create_superuser', False)
    monkeypatch.setattr(lifespan_module, 'async_engine', AsyncMock())
    monkeypatch.setattr(lifespan_module, 'fullauth', AsyncMock())
    configure_logging(level='WARNING', output='console')

    async with lifespan_module.lifespan(main.app):
        pass

    assert 'config.demo_secret_key' not in capsys.readouterr().out
