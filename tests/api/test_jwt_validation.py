from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from fastapi_fullauth.core.tokens import TokenEngine
from fastapi_fullauth.dependencies import CurrentUser
from fastapi_fullauth.fullauth import FullAuth
from httpx import ASGITransport, AsyncClient, Response

from tests.data.users import PRIMARY_USER
from tests.factories import UserFactory


@pytest.fixture
def protected_app(fullauth: FullAuth) -> FastAPI:
    """Мини-приложение с защищённой ручкой /me (зависимость CurrentUser)."""
    app = FastAPI()
    fullauth.bind(app)

    @app.get('/me')
    async def me(user: CurrentUser) -> dict[str, str]:
        """Возвращает email пользователя из access-токена."""
        return {'email': user.email}

    return app


@pytest.fixture
async def client(protected_app: FastAPI) -> AsyncIterator[AsyncClient]:
    """HTTP-клиент поверх приложения с защищённой ручкой."""
    transport = ASGITransport(app=protected_app)
    async with AsyncClient(transport=transport, base_url='http://test') as http_client:
        yield http_client


def _access_token(
    fullauth: FullAuth, user_id: object, claims: dict[str, str | None]
) -> str:
    """Access-токен с подменёнными issuer/audience (SECRET_KEY тот же)."""
    config = fullauth.config.model_copy(update=claims)
    return TokenEngine(config=config).create_access_token(user_id=str(user_id))


async def _get_me(client: AsyncClient, token: str) -> Response:
    """GET /me с Bearer-токеном."""
    return await client.get('/me', headers={'Authorization': f'Bearer {token}'})


async def test_own_token_is_accepted(
    client: AsyncClient, fullauth: FullAuth, user_factory: UserFactory
) -> None:
    """Токен со своими iss/aud из настроек проходит в защищённую ручку."""
    user = await user_factory(PRIMARY_USER)

    response = await _get_me(client, _access_token(fullauth, user.id, {}))

    assert response.status_code == 200
    assert response.json() == {'email': PRIMARY_USER.email}


async def test_foreign_issuer_is_rejected(
    client: AsyncClient, fullauth: FullAuth, user_factory: UserFactory
) -> None:
    """Токен с чужим issuer получает 401 и WWW-Authenticate: Bearer."""
    user = await user_factory(PRIMARY_USER)
    token = _access_token(fullauth, user.id, {'JWT_ISSUER': 'another-service'})

    response = await _get_me(client, token)

    assert response.status_code == 401
    assert response.headers['WWW-Authenticate'] == 'Bearer'


async def test_foreign_audience_is_rejected(
    client: AsyncClient, fullauth: FullAuth, user_factory: UserFactory
) -> None:
    """Токен с чужим audience получает 401 и WWW-Authenticate: Bearer."""
    user = await user_factory(PRIMARY_USER)
    token = _access_token(fullauth, user.id, {'JWT_AUDIENCE': 'another-audience'})

    response = await _get_me(client, token)

    assert response.status_code == 401
    assert response.headers['WWW-Authenticate'] == 'Bearer'


async def test_token_without_claims_is_rejected(
    client: AsyncClient, fullauth: FullAuth, user_factory: UserFactory
) -> None:
    """Токен без iss/aud отклоняется: при включённых настройках они обязательны."""
    user = await user_factory(PRIMARY_USER)
    token = _access_token(fullauth, user.id, {'JWT_ISSUER': None, 'JWT_AUDIENCE': None})

    response = await _get_me(client, token)

    assert response.status_code == 401
