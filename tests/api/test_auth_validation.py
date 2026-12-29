"""API-тесты валидации тел запросов auth: null, NaN, битый JSON, лишние поля."""

import pytest
from fastapi_fullauth.adapters import SQLAlchemyAdapter
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.user import User
from tests.data.users import PRIMARY_USER
from tests.factories import UserFactory

AUTH_PREFIX = '/api/v1/auth'
JSON_HEADERS = {'Content-Type': 'application/json'}

# Невалидные тела для register: null, нестроковые типы, пустые строки.
INVALID_REGISTER_PAYLOADS: tuple[dict[str, object], ...] = (
    {},
    {'email': None, 'password': None},
    {'email': None, 'password': PRIMARY_USER.password},
    {'email': PRIMARY_USER.email, 'password': None},
    {'email': 123, 'password': PRIMARY_USER.password},
    {'email': PRIMARY_USER.email, 'password': 12345678},
    {'email': ['user@example.com'], 'password': PRIMARY_USER.password},
    {'email': PRIMARY_USER.email, 'password': {'value': 'secret'}},
    {'email': True, 'password': PRIMARY_USER.password},
    {'email': '', 'password': PRIMARY_USER.password},
    {'email': '   ', 'password': PRIMARY_USER.password},
    {'email': PRIMARY_USER.email, 'password': ''},
)

# Невалидные тела для login: поля обязательны и должны быть строками.
INVALID_LOGIN_PAYLOADS: tuple[dict[str, object], ...] = (
    {},
    {'email': None, 'password': None},
    {'email': None, 'password': PRIMARY_USER.password},
    {'email': PRIMARY_USER.email, 'password': None},
    {'email': 123, 'password': PRIMARY_USER.password},
    {'email': PRIMARY_USER.email, 'password': 12345678},
    {'email': ['user@example.com'], 'password': PRIMARY_USER.password},
)

# Сырые тела: битый JSON, NaN/Infinity (json.loads их принимает), не объект.
RAW_INVALID_BODIES: tuple[str, ...] = (
    '{',
    'not json at all',
    '{"email": "nan@example.com", "password": NaN}',
    '{"email": NaN, "password": "StrongPass123"}',
    '{"email": "inf@example.com", "password": Infinity}',
    '[]',
    'null',
)


async def _users_count(db_session: AsyncSession) -> int:
    """Количество пользователей в тестовой БД."""
    return await db_session.scalar(select(func.count()).select_from(User)) or 0


@pytest.mark.parametrize('payload', INVALID_REGISTER_PAYLOADS, ids=repr)
async def test_register_rejects_invalid_payload(
    client: AsyncClient, db_session: AsyncSession, payload: dict[str, object]
) -> None:
    """null, нестроковые типы и пустые поля дают 422 и не создают пользователя."""
    response = await client.post(f'{AUTH_PREFIX}/register', json=payload)

    assert response.status_code == 422
    assert await _users_count(db_session) == 0


@pytest.mark.parametrize('body', RAW_INVALID_BODIES, ids=repr)
async def test_register_rejects_raw_invalid_body(
    client: AsyncClient, db_session: AsyncSession, body: str
) -> None:
    """Битый JSON, NaN/Infinity и не-объект дают 422, а не 500."""
    response = await client.post(
        f'{AUTH_PREFIX}/register', content=body, headers=JSON_HEADERS
    )

    assert response.status_code == 422
    assert isinstance(response.json()['detail'], list)
    assert await _users_count(db_session) == 0


async def test_register_rejects_non_json_content_type(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """JSON-тело с Content-Type text/plain не принимается (422)."""
    response = await client.post(
        f'{AUTH_PREFIX}/register',
        content='{"email": "user@example.com", "password": "StrongPass123"}',
        headers={'Content-Type': 'text/plain'},
    )

    assert response.status_code == 422
    assert await _users_count(db_session) == 0


@pytest.mark.parametrize(
    ('field', 'value'),
    (
        ('password', 'x' * 4097),
        ('email', f'{"a" * 250}@example.com'),
    ),
    ids=('long-password', 'long-email'),
)
async def test_register_rejects_oversized_fields(
    client: AsyncClient,
    db_session: AsyncSession,
    field: str,
    value: str,
) -> None:
    """Слишком длинные пароль и email отклоняются валидацией (422)."""
    payload = {**PRIMARY_USER.as_payload(), field: value}

    response = await client.post(f'{AUTH_PREFIX}/register', json=payload)

    assert response.status_code == 422
    assert await _users_count(db_session) == 0


async def test_register_ignores_privileged_extra_fields(
    client: AsyncClient, adapter: SQLAlchemyAdapter
) -> None:
    """Лишние поля вроде is_superuser и roles игнорируются и не дают прав."""
    payload = {
        **PRIMARY_USER.as_payload(),
        'is_superuser': True,
        'is_verified': True,
        'roles': ['admin'],
    }

    response = await client.post(f'{AUTH_PREFIX}/register', json=payload)

    assert response.status_code == 202
    stored = await adapter.get_user_by_email(PRIMARY_USER.email)
    assert stored is not None
    assert stored.is_superuser is False
    assert stored.is_verified is False
    assert await adapter.get_user_roles(stored.id) == []


@pytest.mark.parametrize('payload', INVALID_LOGIN_PAYLOADS, ids=repr)
async def test_login_rejects_invalid_payload(
    client: AsyncClient, payload: dict[str, object]
) -> None:
    """null и нестроковые типы в теле логина дают 422."""
    response = await client.post(f'{AUTH_PREFIX}/login', json=payload)

    assert response.status_code == 422


@pytest.mark.parametrize('body', RAW_INVALID_BODIES, ids=repr)
async def test_login_rejects_raw_invalid_body(client: AsyncClient, body: str) -> None:
    """Битый JSON, NaN/Infinity и не-объект в логине дают 422, а не 500."""
    response = await client.post(
        f'{AUTH_PREFIX}/login', content=body, headers=JSON_HEADERS
    )

    assert response.status_code == 422
    assert isinstance(response.json()['detail'], list)


async def test_login_ignores_extra_fields(
    client: AsyncClient, user_factory: UserFactory
) -> None:
    """Лишние поля логина игнорируются: флаги из тела не применяются."""
    await user_factory(PRIMARY_USER)
    payload = {
        **PRIMARY_USER.as_payload(),
        'is_superuser': True,
        'is_active': False,
    }

    response = await client.post(f'{AUTH_PREFIX}/login', json=payload)

    assert response.status_code == 200
    assert response.json()['user']['is_superuser'] is False


async def test_validation_error_hides_secret_input(client: AsyncClient) -> None:
    """422 не возвращает input для пароля и других секретных полей."""
    secret = 'SecretPassword123'

    response = await client.post(
        f'{AUTH_PREFIX}/login',
        json={'email': PRIMARY_USER.email, 'password': [secret]},
    )

    assert response.status_code == 422
    detail = response.json()['detail']
    password_errors = [
        item
        for item in detail
        if any(part == 'password' for part in item.get('loc', []))
    ]
    assert password_errors
    assert all('input' not in item for item in password_errors)
    assert secret not in response.text


@pytest.mark.parametrize(
    'payload',
    ({}, {'refresh_token': None}, {'refresh_token': 'nonsense'}),
    ids=('empty-body', 'null-token', 'garbage-token'),
)
async def test_refresh_rejects_missing_or_invalid_token(
    client: AsyncClient, payload: dict[str, object]
) -> None:
    """Пустое тело, null и мусорный refresh-токен дают 401."""
    response = await client.post(f'{AUTH_PREFIX}/refresh', json=payload)

    assert response.status_code == 401


async def test_refresh_rejects_non_string_token(client: AsyncClient) -> None:
    """Нестроковый refresh_token отклоняется валидацией (422)."""
    response = await client.post(
        f'{AUTH_PREFIX}/refresh', json={'refresh_token': 12345}
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    'body',
    ('{', '{"refresh_token": NaN}', '[]'),
    ids=('broken-json', 'nan-token', 'json-array'),
)
async def test_refresh_rejects_broken_body(client: AsyncClient, body: str) -> None:
    """Битый JSON и NaN в refresh дают 422, а не 500."""
    response = await client.post(
        f'{AUTH_PREFIX}/refresh', content=body, headers=JSON_HEADERS
    )

    assert response.status_code == 422
    assert isinstance(response.json()['detail'], list)


@pytest.mark.parametrize(
    'headers',
    (
        {'Authorization': 'Bearer nonsense'},
        {'Authorization': 'Bearer '},
        {'Authorization': 'Basic dXNlcjpwYXNz'},
        {'Authorization': ''},
    ),
    ids=('bad-token', 'empty-bearer', 'basic-scheme', 'empty-header'),
)
async def test_logout_rejects_invalid_authorization_header(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    """Битый, пустой или не-Bearer заголовок Authorization даёт 401."""
    response = await client.post(f'{AUTH_PREFIX}/logout', headers=headers)

    assert response.status_code == 401
