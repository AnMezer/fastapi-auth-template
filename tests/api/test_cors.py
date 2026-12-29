import pytest
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi_fullauth.fullauth import FullAuth
from httpx import ASGITransport, AsyncClient

from src import main
from src.core.config import settings

ALLOWED_ORIGIN = 'http://allowed.test'
FOREIGN_ORIGIN = 'http://evil.test'


def _app_with_origins(monkeypatch: pytest.MonkeyPatch, origins: list[str]) -> FastAPI:
    """Собирает приложение с заданным списком разрешённых origin."""
    monkeypatch.setattr(settings, 'allowed_origins', origins)
    return main.create_app()


def _client_for(app: FastAPI) -> AsyncClient:
    """HTTP-клиент поверх приложения (lifespan не запускается)."""
    transport = ASGITransport(app=app)
    return AsyncClient(transport=transport, base_url='http://test')


async def test_allowed_origin_gets_cors_headers(
    monkeypatch: pytest.MonkeyPatch, fullauth: FullAuth
) -> None:
    """Разрешённый origin получает Access-Control-Allow-Origin в ответе."""
    app = _app_with_origins(monkeypatch, [ALLOWED_ORIGIN])

    async with _client_for(app) as client:
        response = await client.get(
            '/api/v1/users/me', headers={'Origin': ALLOWED_ORIGIN}
        )

    assert response.status_code == 401
    assert response.headers['access-control-allow-origin'] == ALLOWED_ORIGIN
    assert response.headers['access-control-allow-credentials'] == 'true'


async def test_allowed_origin_gets_cors_headers_on_success(
    monkeypatch: pytest.MonkeyPatch, fullauth: FullAuth
) -> None:
    """Успешный ответ с разрешённого origin тоже получает CORS-заголовки."""
    monkeypatch.setattr(settings, 'enable_docs', True)
    app = _app_with_origins(monkeypatch, [ALLOWED_ORIGIN])

    async with _client_for(app) as client:
        response = await client.get('/openapi.json', headers={'Origin': ALLOWED_ORIGIN})

    assert response.status_code == 200
    assert response.headers['access-control-allow-origin'] == ALLOWED_ORIGIN
    assert response.headers['access-control-allow-credentials'] == 'true'


async def test_preflight_for_allowed_origin(
    monkeypatch: pytest.MonkeyPatch, fullauth: FullAuth
) -> None:
    """Preflight OPTIONS с разрешённого origin получает 200 и CORS-заголовки."""
    app = _app_with_origins(monkeypatch, [ALLOWED_ORIGIN])

    async with _client_for(app) as client:
        response = await client.options(
            '/api/v1/users/me',
            headers={
                'Origin': ALLOWED_ORIGIN,
                'Access-Control-Request-Method': 'GET',
                'Access-Control-Request-Headers': 'Authorization',
            },
        )

    assert response.status_code == 200
    assert response.headers['access-control-allow-origin'] == ALLOWED_ORIGIN
    assert 'GET' in response.headers['access-control-allow-methods']
    assert 'authorization' in response.headers['access-control-allow-headers'].lower()


async def test_foreign_origin_gets_no_cors_headers(
    monkeypatch: pytest.MonkeyPatch, fullauth: FullAuth
) -> None:
    """Чужой origin не получает CORS-заголовков, его preflight отклоняется."""
    app = _app_with_origins(monkeypatch, [ALLOWED_ORIGIN])

    async with _client_for(app) as client:
        response = await client.get(
            '/api/v1/users/me', headers={'Origin': FOREIGN_ORIGIN}
        )
        preflight = await client.options(
            '/api/v1/users/me',
            headers={
                'Origin': FOREIGN_ORIGIN,
                'Access-Control-Request-Method': 'GET',
            },
        )

    assert response.status_code == 401
    assert 'access-control-allow-origin' not in response.headers
    assert preflight.status_code == 400
    assert 'access-control-allow-origin' not in preflight.headers


@pytest.mark.parametrize('origin', ('http://allowed.test.evil.test', 'null'), ids=repr)
async def test_foreign_origin_variants_get_no_cors_headers(
    monkeypatch: pytest.MonkeyPatch, fullauth: FullAuth, origin: str
) -> None:
    """Origin с подменой суффикса или null не получает CORS-заголовков."""
    app = _app_with_origins(monkeypatch, [ALLOWED_ORIGIN])

    async with _client_for(app) as client:
        response = await client.get('/api/v1/users/me', headers={'Origin': origin})

    assert response.status_code == 401
    assert 'access-control-allow-origin' not in response.headers


async def test_empty_origins_disables_cors(
    monkeypatch: pytest.MonkeyPatch, fullauth: FullAuth
) -> None:
    """Пустой список origin: middleware не добавляется, CORS-заголовков нет."""
    app = _app_with_origins(monkeypatch, [])

    assert not any(m.cls is CORSMiddleware for m in app.user_middleware)

    async with _client_for(app) as client:
        response = await client.get(
            '/api/v1/users/me', headers={'Origin': ALLOWED_ORIGIN}
        )
        preflight = await client.options(
            '/api/v1/users/me',
            headers={
                'Origin': ALLOWED_ORIGIN,
                'Access-Control-Request-Method': 'GET',
            },
        )

    assert response.status_code == 401
    assert 'access-control-allow-origin' not in response.headers
    assert preflight.status_code == 405
    assert 'access-control-allow-origin' not in preflight.headers
