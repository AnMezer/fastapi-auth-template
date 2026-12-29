from uuid import uuid4

import pytest
from fastapi_fullauth.adapters import SQLAlchemyAdapter
from fastapi_fullauth.fullauth import FullAuth
from httpx import AsyncClient

from tests.api.users_helpers import USERS_PREFIX, auth_headers, token_for
from tests.data.users import PRIMARY_USER, ROLE_ADMIN, SECOND_USER
from tests.factories import UserFactory


async def test_users_me_requires_token(client: AsyncClient) -> None:
    """GET /users/me без токена отдаёт 401 с WWW-Authenticate: Bearer."""
    response = await client.get(f'{USERS_PREFIX}/me')

    assert response.status_code == 401
    assert response.headers['WWW-Authenticate'] == 'Bearer'


async def test_users_me_rejects_broken_token(
    client: AsyncClient, fullauth: FullAuth
) -> None:
    """Битый access-токен отклоняется (401)."""
    response = await client.get(f'{USERS_PREFIX}/me', headers=auth_headers('not-a-jwt'))

    assert response.status_code == 401


async def test_users_get_by_id_requires_token(client: AsyncClient) -> None:
    """GET /users/{id} без токена отдаёт 401 с WWW-Authenticate: Bearer."""
    response = await client.get(f'{USERS_PREFIX}/{uuid4()}')

    assert response.status_code == 401
    assert response.headers['WWW-Authenticate'] == 'Bearer'


async def test_users_me_returns_own_profile(
    client: AsyncClient, fullauth: FullAuth, user_factory: UserFactory
) -> None:
    """С токеном возвращается свой профиль: id, email и флаги."""
    user = await user_factory(PRIMARY_USER)

    response = await client.get(
        f'{USERS_PREFIX}/me', headers=auth_headers(token_for(fullauth, user.id))
    )

    assert response.status_code == 200
    assert response.json() == {
        'id': str(user.id),
        'email': PRIMARY_USER.email,
        'is_active': True,
        'is_verified': False,
        'is_superuser': False,
    }


async def test_users_get_own_id_matches_me(
    client: AsyncClient, fullauth: FullAuth, user_factory: UserFactory
) -> None:
    """GET /users/{свой id} отдаёт то же точное тело, что /users/me."""
    user = await user_factory(PRIMARY_USER)
    headers = auth_headers(token_for(fullauth, user.id))

    me = await client.get(f'{USERS_PREFIX}/me', headers=headers)
    own = await client.get(f'{USERS_PREFIX}/{user.id}', headers=headers)

    expected = {
        'id': str(user.id),
        'email': PRIMARY_USER.email,
        'is_active': True,
        'is_verified': False,
        'is_superuser': False,
    }
    assert me.status_code == 200
    assert own.status_code == 200
    assert me.json() == expected
    assert own.json() == expected


async def test_users_get_other_id_returns_only_id(
    client: AsyncClient, fullauth: FullAuth, user_factory: UserFactory
) -> None:
    """Чужой профиль обычному пользователю: только id."""
    user = await user_factory(PRIMARY_USER)
    other = await user_factory(SECOND_USER)

    response = await client.get(
        f'{USERS_PREFIX}/{other.id}',
        headers=auth_headers(token_for(fullauth, user.id)),
    )

    assert response.status_code == 200
    assert response.json() == {'id': str(other.id)}


async def test_users_get_other_id_as_admin_returns_full_profile(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """Админ видит чужой профиль целиком (UserRead)."""
    admin = await user_factory(PRIMARY_USER)
    other = await user_factory(SECOND_USER)
    await adapter.assign_role(admin.id, ROLE_ADMIN)

    response = await client.get(
        f'{USERS_PREFIX}/{other.id}',
        headers=auth_headers(token_for(fullauth, admin.id)),
    )

    assert response.status_code == 200
    assert response.json() == {
        'id': str(other.id),
        'email': SECOND_USER.email,
        'is_active': True,
        'is_verified': False,
        'is_superuser': False,
    }


async def test_users_get_other_id_as_superuser_returns_full_profile(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """Суперпользователь видит чужой профиль целиком (UserRead)."""
    admin = await user_factory(PRIMARY_USER)
    other = await user_factory(SECOND_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})

    response = await client.get(
        f'{USERS_PREFIX}/{other.id}',
        headers=auth_headers(token_for(fullauth, admin.id)),
    )

    assert response.status_code == 200
    assert response.json() == {
        'id': str(other.id),
        'email': SECOND_USER.email,
        'is_active': True,
        'is_verified': False,
        'is_superuser': False,
    }


async def test_users_get_unknown_id_returns_404(
    client: AsyncClient, fullauth: FullAuth, user_factory: UserFactory
) -> None:
    """Несуществующий id даёт 404."""
    user = await user_factory(PRIMARY_USER)

    response = await client.get(
        f'{USERS_PREFIX}/{uuid4()}',
        headers=auth_headers(token_for(fullauth, user.id)),
    )

    assert response.status_code == 404
    assert response.json() == {'detail': 'Пользователь не найден'}


async def test_users_me_put_not_exposed(
    client: AsyncClient, fullauth: FullAuth, user_factory: UserFactory
) -> None:
    """PUT /users/me не подключён (405): такого метода нет ни у одного маршрута."""
    user = await user_factory(PRIMARY_USER)

    response = await client.put(
        f'{USERS_PREFIX}/me', headers=auth_headers(token_for(fullauth, user.id))
    )

    assert response.status_code == 405


@pytest.mark.parametrize('method', ('PATCH', 'DELETE'))
async def test_users_me_patch_delete_requires_token(
    client: AsyncClient, method: str
) -> None:
    """PATCH/DELETE /users/me без токена отдают 401."""
    response = await client.request(method, f'{USERS_PREFIX}/me')

    assert response.status_code == 401


@pytest.mark.parametrize('method', ('PATCH', 'DELETE'))
async def test_users_me_patch_delete_forbidden_for_plain_user(
    client: AsyncClient, fullauth: FullAuth, user_factory: UserFactory, method: str
) -> None:
    """PATCH/DELETE /users/me обычному пользователю: 403 (нужен суперпользователь)."""
    user = await user_factory(PRIMARY_USER)

    response = await client.request(
        method,
        f'{USERS_PREFIX}/me',
        headers=auth_headers(token_for(fullauth, user.id)),
    )

    assert response.status_code == 403


@pytest.mark.parametrize('method', ('PATCH', 'DELETE'))
async def test_users_me_patch_delete_rejected_for_superuser(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
    method: str,
) -> None:
    """Даже суперпользователю PATCH/DELETE /users/me отвечают 422: me не UUID."""
    user = await user_factory(PRIMARY_USER)
    await adapter.update_user(user.id, {'is_superuser': True})

    response = await client.request(
        method,
        f'{USERS_PREFIX}/me',
        headers=auth_headers(token_for(fullauth, user.id)),
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    'raw_id', ('not-a-uuid', '123', 'null', 'me-unknown'), ids=repr
)
async def test_users_get_rejects_non_uuid_id(
    client: AsyncClient,
    fullauth: FullAuth,
    user_factory: UserFactory,
    raw_id: str,
) -> None:
    """Невалидный user_id в пути отклоняется валидацией (422)."""
    user = await user_factory(PRIMARY_USER)

    response = await client.get(
        f'{USERS_PREFIX}/{raw_id}',
        headers=auth_headers(token_for(fullauth, user.id)),
    )

    assert response.status_code == 422
    assert isinstance(response.json()['detail'], list)
