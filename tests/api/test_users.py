from uuid import uuid4

import pytest
from fastapi_fullauth.adapters import SQLAlchemyAdapter
from fastapi_fullauth.fullauth import FullAuth
from fastapi_fullauth.types import CreateUserSchema
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.user import UserRole
from tests.data.users import (
    PRIMARY_USER,
    ROLE_ADMIN,
    SECOND_USER,
    SUPERUSER,
    WRONG_PASSWORD,
    UserData,
)
from tests.factories import UserFactory

USERS_PREFIX = '/api/v1/users'
AUTH_PREFIX = '/api/v1/auth'
JSON_HEADERS = {'Content-Type': 'application/json'}
NEW_PASSWORD = 'NewStrongPass123'
WEAK_PASSWORDS = ('short', '')

# Невалидные тела смены пароля: null и нестроковые типы (422 от Pydantic).
INVALID_CHANGE_PASSWORD_PAYLOADS: tuple[dict[str, object], ...] = (
    {},
    {'new_password': None},
    {'current_password': None, 'new_password': None},
    {'current_password': 123, 'new_password': NEW_PASSWORD},
    {'current_password': PRIMARY_USER.password, 'new_password': 12345678},
    {'current_password': ['x'], 'new_password': NEW_PASSWORD},
)

# Без текущего пароля, null или пустой: библиотека считает его неверным (400).
MISSING_CURRENT_PASSWORD_PAYLOADS: tuple[dict[str, object], ...] = (
    {'new_password': NEW_PASSWORD},
    {'current_password': None, 'new_password': NEW_PASSWORD},
    {'current_password': '', 'new_password': NEW_PASSWORD},
)

# Сырые тела: битый JSON, NaN/Infinity (json.loads их принимает), не объект.
RAW_INVALID_BODIES: tuple[str, ...] = (
    '{',
    'not json at all',
    '{"current_password": "StrongPass123", "new_password": NaN}',
    '{"current_password": NaN, "new_password": "NewStrongPass123"}',
    '{"current_password": "StrongPass123", "new_password": Infinity}',
    '[]',
    'null',
)

# Невалидные тела PATCH: null, пустые строки, нестроковые типы, лишние поля.
INVALID_USER_UPDATE_PAYLOADS: tuple[dict[str, object], ...] = (
    {'email': None},
    {'is_active': None},
    {'is_verified': None},
    {'email': ''},
    {'email': 'not-an-email'},
    {'email': 123},
    {'is_active': 'maybe'},
    {'is_active': []},
    {'is_superuser': True},
)

# Сырые тела PATCH: битый JSON, NaN/Infinity (json.loads их принимает), не объект.
RAW_INVALID_USER_UPDATE_BODIES: tuple[str, ...] = (
    '{',
    'not json at all',
    '{"is_active": NaN}',
    '{"is_verified": Infinity}',
    '{"email": NaN}',
    '[]',
    'null',
)


def _token_for(fullauth: FullAuth, user_id: object) -> str:
    """Access-токен для пользователя с заданным id."""
    return fullauth.token_engine.create_access_token(user_id=str(user_id))


def _auth_headers(token: str) -> dict[str, str]:
    """Заголовок Authorization с Bearer-токеном."""
    return {'Authorization': f'Bearer {token}'}


async def _login_tokens(client: AsyncClient, data: UserData) -> dict[str, str]:
    """Логинится через API и возвращает тело ответа с токенами."""
    response = await client.post(f'{AUTH_PREFIX}/login', json=data.as_payload())
    assert response.status_code == 200
    return response.json()


async def test_users_me_requires_token(client: AsyncClient) -> None:
    """GET /users/me без токена отдаёт 401 с WWW-Authenticate: Bearer."""
    response = await client.get(f'{USERS_PREFIX}/me')

    assert response.status_code == 401
    assert response.headers['WWW-Authenticate'] == 'Bearer'


async def test_users_me_rejects_broken_token(
    client: AsyncClient, fullauth: FullAuth
) -> None:
    """Битый access-токен отклоняется (401)."""
    response = await client.get(
        f'{USERS_PREFIX}/me', headers=_auth_headers('not-a-jwt')
    )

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
        f'{USERS_PREFIX}/me', headers=_auth_headers(_token_for(fullauth, user.id))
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
    headers = _auth_headers(_token_for(fullauth, user.id))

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
        headers=_auth_headers(_token_for(fullauth, user.id)),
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
        headers=_auth_headers(_token_for(fullauth, admin.id)),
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
        headers=_auth_headers(_token_for(fullauth, admin.id)),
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
        headers=_auth_headers(_token_for(fullauth, user.id)),
    )

    assert response.status_code == 404
    assert response.json() == {'detail': 'Пользователь не найден'}


async def test_change_password_requires_token(client: AsyncClient) -> None:
    """POST /users/me/change-password без токена отдаёт 401."""
    response = await client.post(
        f'{USERS_PREFIX}/me/change-password',
        json={'current_password': PRIMARY_USER.password, 'new_password': NEW_PASSWORD},
    )

    assert response.status_code == 401
    assert response.headers['WWW-Authenticate'] == 'Bearer'


async def test_change_password_switches_login_password(
    client: AsyncClient, user_factory: UserFactory
) -> None:
    """Смена пароля отзывает старые сессии: старые токены и пароль не работают."""
    await user_factory(PRIMARY_USER)
    tokens = await _login_tokens(client, PRIMARY_USER)
    me_before = await client.get(
        f'{USERS_PREFIX}/me', headers=_auth_headers(tokens['access_token'])
    )
    assert me_before.status_code == 200

    response = await client.post(
        f'{USERS_PREFIX}/me/change-password',
        json={'current_password': PRIMARY_USER.password, 'new_password': NEW_PASSWORD},
        headers=_auth_headers(tokens['access_token']),
    )

    assert response.status_code == 200
    assert response.json() == {'detail': 'Password changed successfully.'}

    old_me = await client.get(
        f'{USERS_PREFIX}/me', headers=_auth_headers(tokens['access_token'])
    )
    old_refresh = await client.post(
        f'{AUTH_PREFIX}/refresh', json={'refresh_token': tokens['refresh_token']}
    )
    assert old_me.status_code == 401
    assert old_refresh.status_code == 401

    old_login = await client.post(
        f'{AUTH_PREFIX}/login',
        json={'email': PRIMARY_USER.email, 'password': PRIMARY_USER.password},
    )
    new_login = await client.post(
        f'{AUTH_PREFIX}/login',
        json={'email': PRIMARY_USER.email, 'password': NEW_PASSWORD},
    )
    assert old_login.status_code == 401
    assert new_login.status_code == 200


async def test_change_password_wrong_current_returns_400(
    client: AsyncClient, fullauth: FullAuth, user_factory: UserFactory
) -> None:
    """Неверный текущий пароль даёт 400."""
    user = await user_factory(PRIMARY_USER)

    response = await client.post(
        f'{USERS_PREFIX}/me/change-password',
        json={'current_password': WRONG_PASSWORD, 'new_password': NEW_PASSWORD},
        headers=_auth_headers(_token_for(fullauth, user.id)),
    )

    assert response.status_code == 400


@pytest.mark.parametrize('new_password', WEAK_PASSWORDS, ids=repr)
async def test_change_password_weak_new_returns_422(
    client: AsyncClient,
    fullauth: FullAuth,
    user_factory: UserFactory,
    new_password: str,
) -> None:
    """Пустой или короткий новый пароль отклоняется библиотекой (422)."""
    user = await user_factory(PRIMARY_USER)

    response = await client.post(
        f'{USERS_PREFIX}/me/change-password',
        json={'current_password': PRIMARY_USER.password, 'new_password': new_password},
        headers=_auth_headers(_token_for(fullauth, user.id)),
    )

    assert response.status_code == 422
    assert isinstance(response.json()['detail'], str)


@pytest.mark.parametrize('payload', MISSING_CURRENT_PASSWORD_PAYLOADS, ids=repr)
async def test_change_password_without_current_returns_400(
    client: AsyncClient,
    fullauth: FullAuth,
    user_factory: UserFactory,
    payload: dict[str, object],
) -> None:
    """Без текущего пароля, с null или пустым - отказ как при неверном пароле."""
    user = await user_factory(PRIMARY_USER)

    response = await client.post(
        f'{USERS_PREFIX}/me/change-password',
        json=payload,
        headers=_auth_headers(_token_for(fullauth, user.id)),
    )

    assert response.status_code == 400


async def test_users_me_put_not_exposed(
    client: AsyncClient, fullauth: FullAuth, user_factory: UserFactory
) -> None:
    """PUT /users/me не подключён (405): такого метода нет ни у одного маршрута."""
    user = await user_factory(PRIMARY_USER)

    response = await client.put(
        f'{USERS_PREFIX}/me', headers=_auth_headers(_token_for(fullauth, user.id))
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
        headers=_auth_headers(_token_for(fullauth, user.id)),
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
        headers=_auth_headers(_token_for(fullauth, user.id)),
    )

    assert response.status_code == 422


@pytest.mark.parametrize('payload', INVALID_CHANGE_PASSWORD_PAYLOADS, ids=repr)
async def test_change_password_rejects_invalid_payload(
    client: AsyncClient,
    fullauth: FullAuth,
    user_factory: UserFactory,
    payload: dict[str, object],
) -> None:
    """null, нестроковые типы и пустые поля дают 422, а не 500."""
    user = await user_factory(PRIMARY_USER)

    response = await client.post(
        f'{USERS_PREFIX}/me/change-password',
        json=payload,
        headers=_auth_headers(_token_for(fullauth, user.id)),
    )

    assert response.status_code == 422
    assert isinstance(response.json()['detail'], list)


@pytest.mark.parametrize('body', RAW_INVALID_BODIES, ids=repr)
async def test_change_password_rejects_raw_invalid_body(
    client: AsyncClient,
    fullauth: FullAuth,
    user_factory: UserFactory,
    body: str,
) -> None:
    """Битый JSON, NaN/Infinity и не-объект дают 422, а не 500."""
    user = await user_factory(PRIMARY_USER)
    headers = {**JSON_HEADERS, **_auth_headers(_token_for(fullauth, user.id))}

    response = await client.post(
        f'{USERS_PREFIX}/me/change-password', content=body, headers=headers
    )

    assert response.status_code == 422
    assert isinstance(response.json()['detail'], list)


async def test_change_password_rejects_non_json_content_type(
    client: AsyncClient, fullauth: FullAuth, user_factory: UserFactory
) -> None:
    """JSON-тело с Content-Type text/plain не принимается (422)."""
    user = await user_factory(PRIMARY_USER)
    headers = {
        **_auth_headers(_token_for(fullauth, user.id)),
        'Content-Type': 'text/plain',
    }

    response = await client.post(
        f'{USERS_PREFIX}/me/change-password',
        content='{"current_password": "StrongPass123", "new_password": "NewStrong"}',
        headers=headers,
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
        headers=_auth_headers(_token_for(fullauth, user.id)),
    )

    assert response.status_code == 422
    assert isinstance(response.json()['detail'], list)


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
        f'{USERS_PREFIX}/all', headers=_auth_headers(_token_for(fullauth, user.id))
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
        f'{USERS_PREFIX}/all', headers=_auth_headers(_token_for(fullauth, admin.id))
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
    headers = _auth_headers(_token_for(fullauth, admin.id))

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
    headers = _auth_headers(_token_for(fullauth, admin.id))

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
        headers=_auth_headers(_token_for(fullauth, admin.id)),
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
        f'{USERS_PREFIX}/all', headers=_auth_headers(_token_for(fullauth, admin.id))
    )

    assert response.status_code == 405


async def test_update_user_requires_token(client: AsyncClient) -> None:
    """PATCH /users/{id} без токена отдаёт 401."""
    response = await client.patch(
        f'{USERS_PREFIX}/{uuid4()}', json={'is_active': False}
    )

    assert response.status_code == 401


async def test_update_user_forbidden_for_plain_user(
    client: AsyncClient, fullauth: FullAuth, user_factory: UserFactory
) -> None:
    """PATCH /users/{id} обычному пользователю: 403."""
    user = await user_factory(PRIMARY_USER)
    other = await user_factory(SECOND_USER)

    response = await client.patch(
        f'{USERS_PREFIX}/{other.id}',
        json={'is_active': False},
        headers=_auth_headers(_token_for(fullauth, user.id)),
    )

    assert response.status_code == 403


async def test_update_user_forbidden_for_admin(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """PATCH /users/{id} админу (без флага суперпользователя) тоже 403."""
    admin = await user_factory(PRIMARY_USER)
    other = await user_factory(SECOND_USER)
    await adapter.assign_role(admin.id, ROLE_ADMIN)

    response = await client.patch(
        f'{USERS_PREFIX}/{other.id}',
        json={'is_active': False},
        headers=_auth_headers(_token_for(fullauth, admin.id)),
    )

    assert response.status_code == 403


async def test_update_user_changes_fields(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """Суперпользователь меняет email и флаги пользователя."""
    admin = await user_factory(PRIMARY_USER)
    other = await user_factory(SECOND_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})

    response = await client.patch(
        f'{USERS_PREFIX}/{other.id}',
        json={'email': 'updated@example.com', 'is_active': False, 'is_verified': True},
        headers=_auth_headers(_token_for(fullauth, admin.id)),
    )

    assert response.status_code == 200
    assert response.json() == {
        'id': str(other.id),
        'email': 'updated@example.com',
        'is_active': False,
        'is_verified': True,
        'is_superuser': False,
    }


async def test_deactivation_revokes_existing_tokens(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """Деактивация ломает уже выданные токены пользователя (401 на access и refresh)."""
    admin = await user_factory(PRIMARY_USER)
    victim = await user_factory(SECOND_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})
    tokens = await _login_tokens(client, SECOND_USER)
    me_before = await client.get(
        f'{USERS_PREFIX}/me', headers=_auth_headers(tokens['access_token'])
    )
    assert me_before.status_code == 200

    response = await client.patch(
        f'{USERS_PREFIX}/{victim.id}',
        json={'is_active': False},
        headers=_auth_headers(_token_for(fullauth, admin.id)),
    )

    assert response.status_code == 200
    assert response.json()['is_active'] is False
    me_after = await client.get(
        f'{USERS_PREFIX}/me', headers=_auth_headers(tokens['access_token'])
    )
    refresh = await client.post(
        f'{AUTH_PREFIX}/refresh', json={'refresh_token': tokens['refresh_token']}
    )
    assert me_after.status_code == 401
    assert refresh.status_code == 401


async def test_update_user_unknown_id_returns_404(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """PATCH несуществующего пользователя: 404."""
    admin = await user_factory(PRIMARY_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})

    response = await client.patch(
        f'{USERS_PREFIX}/{uuid4()}',
        json={'is_active': False},
        headers=_auth_headers(_token_for(fullauth, admin.id)),
    )

    assert response.status_code == 404
    assert response.json() == {'detail': 'Пользователь не найден'}


async def test_update_user_duplicate_email_returns_409(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """Занятый email при PATCH: 409 от обработчика IntegrityError."""
    admin = await user_factory(PRIMARY_USER)
    other = await user_factory(SECOND_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})

    response = await client.patch(
        f'{USERS_PREFIX}/{other.id}',
        json={'email': PRIMARY_USER.email},
        headers=_auth_headers(_token_for(fullauth, admin.id)),
    )

    assert response.status_code == 409


@pytest.mark.parametrize('payload', INVALID_USER_UPDATE_PAYLOADS, ids=repr)
async def test_update_user_rejects_invalid_payload(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
    payload: dict[str, object],
) -> None:
    """null, пустые строки, нестроковые типы и лишние поля дают 422, а не 500."""
    admin = await user_factory(PRIMARY_USER)
    other = await user_factory(SECOND_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})

    response = await client.patch(
        f'{USERS_PREFIX}/{other.id}',
        json=payload,
        headers=_auth_headers(_token_for(fullauth, admin.id)),
    )

    assert response.status_code == 422
    assert isinstance(response.json()['detail'], list)


@pytest.mark.parametrize('body', RAW_INVALID_USER_UPDATE_BODIES, ids=repr)
async def test_update_user_rejects_raw_invalid_body(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
    body: str,
) -> None:
    """Битый JSON, NaN/Infinity и не-объект дают 422, а не 500."""
    admin = await user_factory(PRIMARY_USER)
    other = await user_factory(SECOND_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})
    headers = {**JSON_HEADERS, **_auth_headers(_token_for(fullauth, admin.id))}

    response = await client.patch(
        f'{USERS_PREFIX}/{other.id}', content=body, headers=headers
    )

    assert response.status_code == 422
    assert isinstance(response.json()['detail'], list)


async def test_update_user_rejects_non_json_content_type(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """JSON-тело с Content-Type text/plain не принимается (422)."""
    admin = await user_factory(PRIMARY_USER)
    other = await user_factory(SECOND_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})
    headers = {
        **_auth_headers(_token_for(fullauth, admin.id)),
        'Content-Type': 'text/plain',
    }

    response = await client.patch(
        f'{USERS_PREFIX}/{other.id}',
        content='{"is_active": false}',
        headers=headers,
    )

    assert response.status_code == 422


async def test_delete_user_requires_token(client: AsyncClient) -> None:
    """DELETE /users/{id} без токена отдаёт 401."""
    response = await client.delete(f'{USERS_PREFIX}/{uuid4()}')

    assert response.status_code == 401


async def test_delete_user_forbidden_for_plain_user(
    client: AsyncClient, fullauth: FullAuth, user_factory: UserFactory
) -> None:
    """DELETE /users/{id} обычному пользователю: 403."""
    user = await user_factory(PRIMARY_USER)
    other = await user_factory(SECOND_USER)

    response = await client.delete(
        f'{USERS_PREFIX}/{other.id}',
        headers=_auth_headers(_token_for(fullauth, user.id)),
    )

    assert response.status_code == 403
    assert response.json() == {'detail': 'Not enough permissions'}


async def test_delete_user_forbidden_for_admin(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """DELETE /users/{id} админу (без флага суперпользователя) тоже 403."""
    admin = await user_factory(PRIMARY_USER)
    other = await user_factory(SECOND_USER)
    await adapter.assign_role(admin.id, ROLE_ADMIN)

    response = await client.delete(
        f'{USERS_PREFIX}/{other.id}',
        headers=_auth_headers(_token_for(fullauth, admin.id)),
    )

    assert response.status_code == 403


async def test_delete_user_removes_account_and_token(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
    db_session: AsyncSession,
) -> None:
    """Суперпользователь удаляет другого: 204, профиль 404, токен 401, роли удалены."""
    admin = await user_factory(PRIMARY_USER)
    victim = await user_factory(SECOND_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})
    await adapter.assign_role(victim.id, ROLE_ADMIN)
    victim_roles_query = (
        select(func.count()).select_from(UserRole).where(UserRole.user_id == victim.id)
    )

    assigned = await db_session.scalar(victim_roles_query)
    response = await client.delete(
        f'{USERS_PREFIX}/{victim.id}',
        headers=_auth_headers(_token_for(fullauth, admin.id)),
    )
    remaining = await db_session.scalar(victim_roles_query)

    assert assigned == 1
    assert response.status_code == 204
    assert response.content == b''
    assert remaining == 0

    deleted = await client.get(
        f'{USERS_PREFIX}/{victim.id}',
        headers=_auth_headers(_token_for(fullauth, admin.id)),
    )
    victim_me = await client.get(
        f'{USERS_PREFIX}/me',
        headers=_auth_headers(_token_for(fullauth, victim.id)),
    )
    assert deleted.status_code == 404
    assert victim_me.status_code == 401


async def test_delete_user_unknown_id_returns_404(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """DELETE несуществующего пользователя: 404."""
    admin = await user_factory(PRIMARY_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})

    response = await client.delete(
        f'{USERS_PREFIX}/{uuid4()}',
        headers=_auth_headers(_token_for(fullauth, admin.id)),
    )

    assert response.status_code == 404
    assert response.json() == {'detail': 'Пользователь не найден'}


async def test_delete_user_self_returns_400(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """Суперпользователь не может удалить собственный аккаунт (400)."""
    admin = await user_factory(PRIMARY_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})

    response = await client.delete(
        f'{USERS_PREFIX}/{admin.id}',
        headers=_auth_headers(_token_for(fullauth, admin.id)),
    )

    assert response.status_code == 400
    assert response.json() == {'detail': 'Нельзя удалить собственный аккаунт'}


@pytest.mark.parametrize('method', ('PATCH', 'DELETE'))
@pytest.mark.parametrize('raw_id', ('not-a-uuid', '123', 'null'), ids=repr)
async def test_users_update_delete_reject_non_uuid_id(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
    method: str,
    raw_id: str,
) -> None:
    """Невалидный user_id в PATCH/DELETE отклоняется валидацией (422)."""
    admin = await user_factory(PRIMARY_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})

    response = await client.request(
        method,
        f'{USERS_PREFIX}/{raw_id}',
        headers=_auth_headers(_token_for(fullauth, admin.id)),
    )

    assert response.status_code == 422
    assert isinstance(response.json()['detail'], list)
