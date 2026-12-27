from uuid import uuid4

import pytest
from fastapi_fullauth.adapters import SQLAlchemyAdapter
from fastapi_fullauth.fullauth import FullAuth
from httpx import AsyncClient

from tests.data.users import (
    PRIMARY_USER,
    ROLE_ADMIN,
    SECOND_USER,
    WRONG_PASSWORD,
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


def _token_for(fullauth: FullAuth, user_id: object) -> str:
    """Access-токен для пользователя с заданным id."""
    return fullauth.token_engine.create_access_token(user_id=str(user_id))


def _auth_headers(token: str) -> dict[str, str]:
    """Заголовок Authorization с Bearer-токеном."""
    return {'Authorization': f'Bearer {token}'}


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
    """GET /users/{свой id} отдаёт то же тело, что /users/me."""
    user = await user_factory(PRIMARY_USER)
    headers = _auth_headers(_token_for(fullauth, user.id))

    me = await client.get(f'{USERS_PREFIX}/me', headers=headers)
    own = await client.get(f'{USERS_PREFIX}/{user.id}', headers=headers)

    assert own.status_code == 200
    assert own.json() == me.json()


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
    assert response.json()['email'] == SECOND_USER.email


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
    client: AsyncClient, fullauth: FullAuth, user_factory: UserFactory
) -> None:
    """Смена пароля проходит: старый пароль не работает, новый работает."""
    user = await user_factory(PRIMARY_USER)

    response = await client.post(
        f'{USERS_PREFIX}/me/change-password',
        json={'current_password': PRIMARY_USER.password, 'new_password': NEW_PASSWORD},
        headers=_auth_headers(_token_for(fullauth, user.id)),
    )

    assert response.status_code == 200
    assert 'detail' in response.json()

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


@pytest.mark.parametrize('method', ('PATCH', 'DELETE', 'PUT'))
async def test_users_me_change_methods_not_exposed(
    client: AsyncClient, fullauth: FullAuth, user_factory: UserFactory, method: str
) -> None:
    """PATCH/DELETE/PUT /users/me не подключены (405), даже с токеном."""
    user = await user_factory(PRIMARY_USER)

    response = await client.request(
        method,
        f'{USERS_PREFIX}/me',
        headers=_auth_headers(_token_for(fullauth, user.id)),
    )

    assert response.status_code == 405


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
