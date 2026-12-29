import pytest
from fastapi_fullauth.adapters import SQLAlchemyAdapter
from fastapi_fullauth.fullauth import FullAuth
from fastapi_fullauth.types import CreateUserSchema
from httpx import AsyncClient

from tests.api.users_helpers import USERS_PREFIX, auth_headers, token_for
from tests.data.users import PRIMARY_USER, ROLE_ADMIN, SECOND_USER, SUPERUSER
from tests.factories import UserFactory


async def test_users_all_requires_token(client: AsyncClient) -> None:
    """GET /users/all без токена отдаёт 401."""
    response = await client.get(f'{USERS_PREFIX}/all')

    assert response.status_code == 401


async def test_users_all_forbidden_for_plain_user(
    client: AsyncClient, fullauth: FullAuth, user_factory: UserFactory
) -> None:
    """GET /users/all обычному пользователю: 403."""
    user = await user_factory(PRIMARY_USER)

    response = await client.get(
        f'{USERS_PREFIX}/all', headers=auth_headers(token_for(fullauth, user.id))
    )

    assert response.status_code == 403
    assert response.json() == {'detail': 'Not enough permissions'}


async def test_users_all_returns_profiles_for_admin(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """Админ получает полные профили всех пользователей."""
    admin = await user_factory(PRIMARY_USER)
    await user_factory(SECOND_USER)
    await adapter.assign_role(admin.id, ROLE_ADMIN)

    response = await client.get(
        f'{USERS_PREFIX}/all', headers=auth_headers(token_for(fullauth, admin.id))
    )

    assert response.status_code == 200
    body = response.json()
    assert {item['email'] for item in body} == {
        PRIMARY_USER.email,
        SECOND_USER.email,
    }
    assert all(
        set(item) == {'id', 'email', 'is_active', 'is_verified', 'is_superuser'}
        for item in body
    )


async def test_users_all_superuser_pagination(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """Суперпользователь видит всех; limit и offset делят список без пересечений."""
    admin = await user_factory(PRIMARY_USER)
    await user_factory(SECOND_USER)
    await user_factory(SUPERUSER)
    await adapter.update_user(admin.id, {'is_superuser': True})
    headers = auth_headers(token_for(fullauth, admin.id))

    everything = await client.get(f'{USERS_PREFIX}/all', headers=headers)
    first = await client.get(f'{USERS_PREFIX}/all?limit=2', headers=headers)
    second = await client.get(f'{USERS_PREFIX}/all?limit=2&offset=2', headers=headers)
    maximum = await client.get(f'{USERS_PREFIX}/all?limit=100', headers=headers)

    assert everything.status_code == 200
    assert first.status_code == 200
    assert second.status_code == 200
    assert maximum.status_code == 200
    everything_ids = [item['id'] for item in everything.json()]
    first_ids = [item['id'] for item in first.json()]
    second_ids = [item['id'] for item in second.json()]
    assert len(everything_ids) == 3
    assert everything_ids == sorted(everything_ids)
    assert first_ids == everything_ids[:2]
    assert second_ids == everything_ids[2:]
    assert [item['id'] for item in maximum.json()] == everything_ids


async def test_users_all_default_limit_and_offset_past_end(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """Без limit отдаётся 50 записей, offset за пределами списка даёт пустой массив."""
    admin = await user_factory(PRIMARY_USER)
    for index in range(50):
        await adapter.create_user(
            CreateUserSchema(
                email=f'bulk{index}@example.com',
                password=PRIMARY_USER.password,
            ),
            hashed_password='not-a-real-hash',
        )
    await adapter.update_user(admin.id, {'is_superuser': True})
    headers = auth_headers(token_for(fullauth, admin.id))

    everything = await client.get(f'{USERS_PREFIX}/all?limit=100', headers=headers)
    default_page = await client.get(f'{USERS_PREFIX}/all', headers=headers)
    past_end = await client.get(f'{USERS_PREFIX}/all?offset=51', headers=headers)

    assert everything.status_code == 200
    assert default_page.status_code == 200
    assert past_end.status_code == 200
    everything_ids = [item['id'] for item in everything.json()]
    assert len(everything_ids) == 51
    assert [item['id'] for item in default_page.json()] == everything_ids[:50]
    assert past_end.json() == []


@pytest.mark.parametrize(
    'params',
    ({'limit': 0}, {'limit': 101}, {'offset': -1}, {'limit': 'abc'}),
    ids=repr,
)
async def test_users_all_rejects_invalid_pagination(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
    params: dict[str, str | int],
) -> None:
    """Невалидные limit/offset отклоняются валидацией (422)."""
    admin = await user_factory(PRIMARY_USER)
    await adapter.assign_role(admin.id, ROLE_ADMIN)

    response = await client.get(
        f'{USERS_PREFIX}/all',
        params=params,
        headers=auth_headers(token_for(fullauth, admin.id)),
    )

    assert response.status_code == 422


async def test_users_all_post_not_allowed(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """POST /users/all не поддерживается (405)."""
    admin = await user_factory(PRIMARY_USER)
    await adapter.assign_role(admin.id, ROLE_ADMIN)

    response = await client.post(
        f'{USERS_PREFIX}/all', headers=auth_headers(token_for(fullauth, admin.id))
    )

    assert response.status_code == 405
