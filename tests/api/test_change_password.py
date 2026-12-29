import pytest
from fastapi_fullauth.fullauth import FullAuth
from httpx import AsyncClient

from tests.api.users_helpers import (
    AUTH_PREFIX,
    INVALID_CHANGE_PASSWORD_PAYLOADS,
    JSON_HEADERS,
    MISSING_CURRENT_PASSWORD_PAYLOADS,
    NEW_PASSWORD,
    RAW_INVALID_BODIES,
    USERS_PREFIX,
    WEAK_PASSWORDS,
    auth_headers,
    login_tokens,
    token_for,
)
from tests.data.users import PRIMARY_USER, WRONG_PASSWORD
from tests.factories import UserFactory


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
    tokens = await login_tokens(client, PRIMARY_USER)
    me_before = await client.get(
        f'{USERS_PREFIX}/me', headers=auth_headers(tokens['access_token'])
    )
    assert me_before.status_code == 200

    response = await client.post(
        f'{USERS_PREFIX}/me/change-password',
        json={'current_password': PRIMARY_USER.password, 'new_password': NEW_PASSWORD},
        headers=auth_headers(tokens['access_token']),
    )

    assert response.status_code == 200
    assert response.json() == {'detail': 'Password changed successfully.'}

    old_me = await client.get(
        f'{USERS_PREFIX}/me', headers=auth_headers(tokens['access_token'])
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
        headers=auth_headers(token_for(fullauth, user.id)),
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
        headers=auth_headers(token_for(fullauth, user.id)),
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
        headers=auth_headers(token_for(fullauth, user.id)),
    )

    assert response.status_code == 400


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
        headers=auth_headers(token_for(fullauth, user.id)),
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
    headers = {**JSON_HEADERS, **auth_headers(token_for(fullauth, user.id))}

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
        **auth_headers(token_for(fullauth, user.id)),
        'Content-Type': 'text/plain',
    }

    response = await client.post(
        f'{USERS_PREFIX}/me/change-password',
        content='{"current_password": "StrongPass123", "new_password": "NewStrong"}',
        headers=headers,
    )

    assert response.status_code == 422
