from collections.abc import AsyncIterator
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from fastapi_fullauth.adapters import SQLAlchemyAdapter
from fastapi_fullauth.fullauth import FullAuth
from fastapi_fullauth.types import UserSchema
from httpx import ASGITransport, AsyncClient, Response

from src.api.dependencies import (
    current_staff,
    current_superuser,
    current_user,
    is_staff,
)
from tests.data.users import PRIMARY_USER, ROLE_ADMIN, ROLE_USER, SECOND_USER
from tests.factories import UserFactory


@pytest.fixture
def dependency_app(fullauth: FullAuth) -> FastAPI:
    """Мини-приложение с ручками под зависимости current_user/staff/superuser."""
    app = FastAPI()
    fullauth.bind(app)

    @app.get('/user')
    async def user_route(
        user: Annotated[UserSchema, Depends(current_user)],
    ) -> dict[str, str]:
        """Ручка авторизованного пользователя."""
        return {'email': user.email}

    @app.get('/staff')
    async def staff_route(
        user: Annotated[UserSchema, Depends(current_staff)],
    ) -> dict[str, str]:
        """Ручка персонала: роль admin или суперпользователь."""
        return {'email': user.email}

    @app.get('/superuser')
    async def superuser_route(
        user: Annotated[UserSchema, Depends(current_superuser)],
    ) -> dict[str, str]:
        """Ручка только суперпользователя."""
        return {'email': user.email}

    return app


@pytest.fixture
async def client(dependency_app: FastAPI) -> AsyncIterator[AsyncClient]:
    """HTTP-клиент поверх мини-приложения."""
    transport = ASGITransport(app=dependency_app)
    async with AsyncClient(transport=transport, base_url='http://test') as http_client:
        yield http_client


def _token_for(fullauth: FullAuth, user_id: object) -> str:
    """Access-токен для пользователя с заданным id."""
    return fullauth.token_engine.create_access_token(user_id=str(user_id))


async def _get(client: AsyncClient, path: str, token: str) -> Response:
    """GET ручки с Bearer-токеном."""
    return await client.get(path, headers={'Authorization': f'Bearer {token}'})


async def test_protected_routes_require_token(client: AsyncClient) -> None:
    """Без токена все три зависимости отдают 401 с WWW-Authenticate: Bearer."""
    for path in ('/user', '/staff', '/superuser'):
        response = await client.get(path)

        assert response.status_code == 401
        assert response.headers['WWW-Authenticate'] == 'Bearer'


async def test_current_user_allows_authenticated_user(
    client: AsyncClient, fullauth: FullAuth, user_factory: UserFactory
) -> None:
    """Авторизованный пользователь без ролей проходит current_user."""
    user = await user_factory(PRIMARY_USER)

    response = await _get(client, '/user', _token_for(fullauth, user.id))

    assert response.status_code == 200
    assert response.json() == {'email': PRIMARY_USER.email}


async def test_plain_user_is_forbidden_for_staff_and_superuser(
    client: AsyncClient, fullauth: FullAuth, user_factory: UserFactory
) -> None:
    """Пользователь без ролей получает 403 на ручках персонала и суперпользователя."""
    user = await user_factory(PRIMARY_USER)
    token = _token_for(fullauth, user.id)

    assert (await _get(client, '/staff', token)).status_code == 403
    assert (await _get(client, '/superuser', token)).status_code == 403


async def test_user_role_is_not_staff(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """Роль user не делает пользователя персоналом: is_staff False и /staff даёт 403."""
    user = await user_factory(PRIMARY_USER)
    await adapter.assign_role(user.id, ROLE_USER)
    token = _token_for(fullauth, user.id)
    stored = await adapter.get_user_by_id(user.id)
    assert stored is not None

    assert await is_staff(stored) is False
    assert (await _get(client, '/staff', token)).status_code == 403


async def test_admin_role_passes_staff_route_only(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """Роль admin даёт доступ к ручке персонала, но не к ручке суперпользователя."""
    user = await user_factory(PRIMARY_USER)
    await adapter.assign_role(user.id, ROLE_ADMIN)
    token = _token_for(fullauth, user.id)

    assert (await _get(client, '/staff', token)).status_code == 200
    assert (await _get(client, '/superuser', token)).status_code == 403


async def test_superuser_passes_both_routes(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """Суперпользователь проходит и ручку персонала, и ручку суперпользователя."""
    user = await user_factory(SECOND_USER)
    await adapter.update_user(user.id, {'is_superuser': True})
    token = _token_for(fullauth, user.id)

    assert (await _get(client, '/staff', token)).status_code == 200
    assert (await _get(client, '/superuser', token)).status_code == 200
