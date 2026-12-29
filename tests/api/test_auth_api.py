"""API-тесты аутентификации через FastAPI (HTTP-клиент поверх ASGI)."""

import asyncio

import pytest
from fastapi import FastAPI
from fastapi_fullauth.adapters import SQLAlchemyAdapter
from fastapi_fullauth.core.crypto import averify_password
from fastapi_fullauth.exceptions import TokenError
from fastapi_fullauth.fullauth import FullAuth
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.core.logging import configure_logging
from src.models.user import User
from src.services import auth as auth_service
from src.services.auth import fullauth
from tests.data.users import (
    INVALID_EMAILS,
    INVALID_PASSWORDS,
    PRIMARY_USER,
    SECOND_USER,
    UNKNOWN_EMAIL,
    WRONG_PASSWORD,
    UserData,
)
from tests.factories import UserFactory

AUTH_PREFIX = '/api/v1/auth'


async def _login_tokens(client: AsyncClient, data: UserData) -> dict[str, str]:
    """Логинится через API и возвращает тело ответа с токенами."""
    response = await client.post(f'{AUTH_PREFIX}/login', json=data.as_payload())
    assert response.status_code == 200
    return response.json()


async def test_register_accepts_new_user_and_hides_existence(
    client: AsyncClient, adapter: SQLAlchemyAdapter
) -> None:
    """Антиэнумерация: регистрация отвечает 202 с общим сообщением."""
    response = await client.post(
        f'{AUTH_PREFIX}/register', json=PRIMARY_USER.as_payload()
    )

    assert response.status_code == 202
    assert response.json() == {
        'detail': (
            "If this email isn't already registered, the account has been created."
        )
    }

    stored = await adapter.get_user_by_email(PRIMARY_USER.email)
    assert stored is not None
    hashed_password = await adapter.get_hashed_password(stored.id)
    assert hashed_password is not None
    assert await averify_password(PRIMARY_USER.password, hashed_password)


async def test_register_duplicate_email_returns_same_response(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Повторная регистрация не раскрывает, что email уже занят."""
    first = await client.post(f'{AUTH_PREFIX}/register', json=PRIMARY_USER.as_payload())
    second = await client.post(
        f'{AUTH_PREFIX}/register', json=PRIMARY_USER.as_payload()
    )

    assert first.status_code == 202
    assert second.status_code == 202
    assert second.json() == first.json()

    users_count = await db_session.scalar(select(func.count()).select_from(User))
    assert users_count == 1


@pytest.mark.parametrize('email', INVALID_EMAILS)
async def test_register_rejects_invalid_email(client: AsyncClient, email: str) -> None:
    """Некорректный email отклоняется валидацией (422)."""
    response = await client.post(
        f'{AUTH_PREFIX}/register',
        json={'email': email, 'password': PRIMARY_USER.password},
    )

    assert response.status_code == 422


@pytest.mark.parametrize('password', INVALID_PASSWORDS)
async def test_register_rejects_short_password(
    client: AsyncClient, password: str
) -> None:
    """Пароль короче минимальной длины отклоняется (422)."""
    response = await client.post(
        f'{AUTH_PREFIX}/register',
        json={'email': PRIMARY_USER.email, 'password': password},
    )

    assert response.status_code == 422


async def test_login_returns_tokens_and_user(
    client: AsyncClient, user_factory: UserFactory
) -> None:
    """Успешный логин возвращает пару токенов и данные пользователя."""
    user = await user_factory(PRIMARY_USER)

    response = await client.post(f'{AUTH_PREFIX}/login', json=PRIMARY_USER.as_payload())

    assert response.status_code == 200
    body = response.json()
    assert body['token_type'] == 'bearer'
    assert body['access_token']
    assert body['refresh_token']
    assert body['expires_in'] > 0
    assert body['user']['id'] == str(user.id)
    assert body['user']['email'] == PRIMARY_USER.email

    payload = await fullauth.token_engine.decode_token(
        body['access_token'], expected_type='access'
    )
    assert payload.sub == str(user.id)


async def test_api_uses_configured_token_expiry_and_password_policy(
    client: AsyncClient,
    app: FastAPI,
    adapter: SQLAlchemyAdapter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Срок access-токена и минимальная длина пароля берутся из Settings."""
    monkeypatch.setattr(settings, 'redis_enabled', False)
    monkeypatch.setattr(settings, 'access_token_expire_minutes', 5)
    monkeypatch.setattr(settings, 'password_min_length', 12)
    fresh = FullAuth(adapter=adapter, config=auth_service._auth_config())
    original = app.state.fullauth
    app.state.fullauth = fresh
    email = 'configured.policy@example.com'
    try:
        too_short = await client.post(
            f'{AUTH_PREFIX}/register',
            json={'email': email, 'password': 'ElevenChars'},
        )
        registered = await client.post(
            f'{AUTH_PREFIX}/register',
            json={'email': email, 'password': 'ExactTwelve!'},
        )
        login = await client.post(
            f'{AUTH_PREFIX}/login',
            json={'email': email, 'password': 'ExactTwelve!'},
        )
    finally:
        app.state.fullauth = original

    assert too_short.status_code == 422
    assert 'at least 12 characters' in too_short.text
    assert registered.status_code == 202
    assert login.status_code == 200
    assert login.json()['expires_in'] == 5 * 60


async def test_login_wrong_password_returns_401(
    client: AsyncClient, user_factory: UserFactory
) -> None:
    """Неверный пароль возвращает 401 без подробностей."""
    await user_factory(PRIMARY_USER)

    response = await client.post(
        f'{AUTH_PREFIX}/login',
        json={'email': PRIMARY_USER.email, 'password': WRONG_PASSWORD},
    )

    assert response.status_code == 401
    assert response.json()['detail'] == 'Could not validate credentials'


async def test_login_unknown_email_returns_401(client: AsyncClient) -> None:
    """Неизвестный email возвращает 401."""
    response = await client.post(
        f'{AUTH_PREFIX}/login',
        json={'email': UNKNOWN_EMAIL, 'password': PRIMARY_USER.password},
    )

    assert response.status_code == 401


async def test_auth_does_not_log_password_or_tokens(
    client: AsyncClient,
    user_factory: UserFactory,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Неудачный и успешный логин, refresh не пишут пароль и токены в лог."""
    await user_factory(PRIMARY_USER)
    configure_logging(level='DEBUG', output='console')

    failed_login = await client.post(
        f'{AUTH_PREFIX}/login',
        json={'email': PRIMARY_USER.email, 'password': WRONG_PASSWORD},
    )
    assert failed_login.status_code == 401
    tokens = await _login_tokens(client, PRIMARY_USER)
    refreshed = await client.post(
        f'{AUTH_PREFIX}/refresh', json={'refresh_token': tokens['refresh_token']}
    )
    assert refreshed.status_code == 200
    rotated = refreshed.json()

    output = capsys.readouterr().out
    assert PRIMARY_USER.password not in output
    assert WRONG_PASSWORD not in output
    for secret in (
        tokens['access_token'],
        tokens['refresh_token'],
        rotated['access_token'],
        rotated['refresh_token'],
    ):
        assert secret not in output


async def test_login_inactive_user_returns_401(
    client: AsyncClient, adapter: SQLAlchemyAdapter, user_factory: UserFactory
) -> None:
    """Деактивированный пользователь получает 401."""
    user = await user_factory(PRIMARY_USER)
    await adapter.update_user(user.id, {'is_active': False})

    response = await client.post(f'{AUTH_PREFIX}/login', json=PRIMARY_USER.as_payload())

    assert response.status_code == 401


async def test_refresh_rotates_tokens(
    client: AsyncClient, user_factory: UserFactory
) -> None:
    """Refresh выдаёт новую пару токенов."""
    await user_factory(PRIMARY_USER)
    tokens = await _login_tokens(client, PRIMARY_USER)

    response = await client.post(
        f'{AUTH_PREFIX}/refresh', json={'refresh_token': tokens['refresh_token']}
    )

    assert response.status_code == 200
    rotated = response.json()
    assert rotated['access_token'] != tokens['access_token']
    assert rotated['refresh_token'] != tokens['refresh_token']
    reused = await client.post(
        f'{AUTH_PREFIX}/refresh', json={'refresh_token': tokens['refresh_token']}
    )
    assert reused.status_code == 401


async def test_refresh_reuse_revokes_session(
    client: AsyncClient, user_factory: UserFactory
) -> None:
    """Повтор старого refresh-токена отзывает всю сессию (401 на оба токена)."""
    await user_factory(PRIMARY_USER)
    tokens = await _login_tokens(client, PRIMARY_USER)
    rotated_response = await client.post(
        f'{AUTH_PREFIX}/refresh', json={'refresh_token': tokens['refresh_token']}
    )
    assert rotated_response.status_code == 200
    rotated = rotated_response.json()

    reuse = await client.post(
        f'{AUTH_PREFIX}/refresh', json={'refresh_token': tokens['refresh_token']}
    )
    assert reuse.status_code == 401

    after_reuse = await client.post(
        f'{AUTH_PREFIX}/refresh', json={'refresh_token': rotated['refresh_token']}
    )
    assert after_reuse.status_code == 401


async def test_refresh_without_token_returns_401(client: AsyncClient) -> None:
    """Refresh без токена возвращает 401."""
    response = await client.post(f'{AUTH_PREFIX}/refresh', json={})

    assert response.status_code == 401


async def test_token_type_is_enforced(
    client: AsyncClient, user_factory: UserFactory
) -> None:
    """Refresh-токен не пускает в /users/me, access-токен не принимается на /refresh."""
    await user_factory(PRIMARY_USER)
    tokens = await _login_tokens(client, PRIMARY_USER)

    me = await client.get(
        '/api/v1/users/me',
        headers={'Authorization': f'Bearer {tokens["refresh_token"]}'},
    )
    refresh = await client.post(
        f'{AUTH_PREFIX}/refresh', json={'refresh_token': tokens['access_token']}
    )

    assert me.status_code == 401
    assert refresh.status_code == 401


async def test_concurrent_refresh_has_single_winner(
    client: AsyncClient, user_factory: UserFactory
) -> None:
    """Два одновременных refresh одним токеном: один 200, второй 401, семья отозвана."""
    await user_factory(PRIMARY_USER)
    tokens = await _login_tokens(client, PRIMARY_USER)
    body = {'refresh_token': tokens['refresh_token']}

    responses = await asyncio.gather(
        client.post(f'{AUTH_PREFIX}/refresh', json=body),
        client.post(f'{AUTH_PREFIX}/refresh', json=body),
    )

    assert sorted(response.status_code for response in responses) == [200, 401]
    winner = next(response for response in responses if response.status_code == 200)
    after_race = await client.post(
        f'{AUTH_PREFIX}/refresh',
        json={'refresh_token': winner.json()['refresh_token']},
    )
    assert after_race.status_code == 401


async def test_logout_rejects_another_user_refresh_token(
    client: AsyncClient, user_factory: UserFactory
) -> None:
    """Чужой refresh при logout по access без family_id не отзывает чужую сессию."""
    caller = await user_factory(PRIMARY_USER)
    await user_factory(SECOND_USER)
    other_tokens = await _login_tokens(client, SECOND_USER)
    caller_access = fullauth.token_engine.create_access_token(user_id=str(caller.id))

    logout = await client.post(
        f'{AUTH_PREFIX}/logout',
        headers={'Authorization': f'Bearer {caller_access}'},
        json={'refresh_token': other_tokens['refresh_token']},
    )
    assert logout.status_code == 204

    other_refresh = await client.post(
        f'{AUTH_PREFIX}/refresh',
        json={'refresh_token': other_tokens['refresh_token']},
    )
    assert other_refresh.status_code == 200
    me = await client.get(
        '/api/v1/users/me',
        headers={'Authorization': f'Bearer {caller_access}'},
    )
    assert me.status_code == 401


async def test_logout_with_own_refresh_fallback_revokes_session(
    client: AsyncClient, user_factory: UserFactory
) -> None:
    """Access без family_id плюс свой refresh: fallback-ветка отзывает семью."""
    user = await user_factory(PRIMARY_USER)
    tokens = await _login_tokens(client, PRIMARY_USER)
    access = fullauth.token_engine.create_access_token(user_id=str(user.id))

    logout = await client.post(
        f'{AUTH_PREFIX}/logout',
        headers={'Authorization': f'Bearer {access}'},
        json={'refresh_token': tokens['refresh_token']},
    )
    assert logout.status_code == 204

    refresh = await client.post(
        f'{AUTH_PREFIX}/refresh', json={'refresh_token': tokens['refresh_token']}
    )
    assert refresh.status_code == 401


async def test_logout_by_access_token_revokes_session(
    client: AsyncClient, user_factory: UserFactory
) -> None:
    """Logout по access-токену завершает сессию и отзывает оба токена."""
    await user_factory(PRIMARY_USER)
    tokens = await _login_tokens(client, PRIMARY_USER)

    logout = await client.post(
        f'{AUTH_PREFIX}/logout',
        headers={'Authorization': f'Bearer {tokens["access_token"]}'},
    )
    assert logout.status_code == 204

    refresh = await client.post(
        f'{AUTH_PREFIX}/refresh', json={'refresh_token': tokens['refresh_token']}
    )
    assert refresh.status_code == 401

    with pytest.raises(TokenError):
        await fullauth.token_engine.decode_token(
            tokens['access_token'], expected_type='access'
        )


async def test_logout_by_refresh_token_revokes_session(
    client: AsyncClient, user_factory: UserFactory
) -> None:
    """Logout по одному refresh-токену завершает сессию."""
    await user_factory(PRIMARY_USER)
    tokens = await _login_tokens(client, PRIMARY_USER)

    logout = await client.post(
        f'{AUTH_PREFIX}/logout', json={'refresh_token': tokens['refresh_token']}
    )
    assert logout.status_code == 204

    refresh = await client.post(
        f'{AUTH_PREFIX}/refresh', json={'refresh_token': tokens['refresh_token']}
    )
    assert refresh.status_code == 401


async def test_logout_without_credentials_returns_401(client: AsyncClient) -> None:
    """Logout без токенов возвращает 401."""
    response = await client.post(f'{AUTH_PREFIX}/logout', json={})

    assert response.status_code == 401


async def test_full_auth_flow_register_login_refresh_logout(
    client: AsyncClient,
) -> None:
    """Сквозной сценарий: регистрация, логин, refresh, logout и отзыв токенов."""
    registered = await client.post(
        f'{AUTH_PREFIX}/register', json=PRIMARY_USER.as_payload()
    )
    assert registered.status_code == 202

    login = await client.post(f'{AUTH_PREFIX}/login', json=PRIMARY_USER.as_payload())
    assert login.status_code == 200
    tokens = login.json()

    refreshed = await client.post(
        f'{AUTH_PREFIX}/refresh', json={'refresh_token': tokens['refresh_token']}
    )
    assert refreshed.status_code == 200
    rotated = refreshed.json()

    logout = await client.post(
        f'{AUTH_PREFIX}/logout',
        headers={'Authorization': f'Bearer {rotated["access_token"]}'},
    )
    assert logout.status_code == 204

    after_logout = await client.post(
        f'{AUTH_PREFIX}/refresh', json={'refresh_token': rotated['refresh_token']}
    )
    assert after_logout.status_code == 401

    old_refresh = await client.post(
        f'{AUTH_PREFIX}/refresh', json={'refresh_token': tokens['refresh_token']}
    )
    assert old_refresh.status_code == 401
