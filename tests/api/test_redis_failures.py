import pytest
from fastapi_fullauth.fullauth import FullAuth
from httpx import AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError

from tests.data.users import PRIMARY_USER, UserData
from tests.factories import UserFactory

AUTH_PREFIX = '/api/v1/auth'
USERS_PREFIX = '/api/v1/users'
NEW_PASSWORD = 'NewStrongPass123'
UNAVAILABLE_BODY = {'detail': 'Сервис временно недоступен'}


class _FailingBlacklist:
    """Blacklist-заглушка: чтения пустые, запись падает как недоступный Redis."""

    async def add(self, jti: str, ttl_seconds: int | None = None) -> None:
        """Имитирует ошибку соединения при записи в Redis."""
        raise RedisConnectionError('redis is down')

    async def is_blacklisted(self, jti: str) -> bool:
        """Имитирует отсутствие записи при чтении."""
        return False

    async def is_any_blacklisted(self, *keys: str) -> bool:
        """Имитирует отсутствие записей при пакетном чтении."""
        return False

    async def aclose(self) -> None:
        """Закрывать нечего."""


@pytest.fixture
def failing_redis(fullauth: FullAuth, monkeypatch: pytest.MonkeyPatch) -> None:
    """Подменяет blacklist на заглушку, падающую при записи как Redis."""
    monkeypatch.setattr(fullauth.token_engine, 'blacklist', _FailingBlacklist())


async def _login_tokens(client: AsyncClient, data: UserData) -> dict[str, str]:
    """Логинится через API и возвращает тело ответа с токенами."""
    response = await client.post(f'{AUTH_PREFIX}/login', json=data.as_payload())
    assert response.status_code == 200
    return response.json()


async def test_logout_returns_503_when_redis_is_unavailable(
    client: AsyncClient, failing_redis: None, user_factory: UserFactory
) -> None:
    """Logout при недоступном Redis отдаёт 503 без деталей ошибки."""
    await user_factory(PRIMARY_USER)
    tokens = await _login_tokens(client, PRIMARY_USER)

    response = await client.post(
        f'{AUTH_PREFIX}/logout',
        headers={'Authorization': f'Bearer {tokens["access_token"]}'},
    )

    assert response.status_code == 503
    assert response.json() == UNAVAILABLE_BODY
    assert 'redis is down' not in response.text


async def test_change_password_returns_503_when_redis_is_unavailable(
    client: AsyncClient, failing_redis: None, user_factory: UserFactory
) -> None:
    """Смена пароля при недоступном Redis отдаёт 503 без деталей ошибки."""
    await user_factory(PRIMARY_USER)
    tokens = await _login_tokens(client, PRIMARY_USER)

    response = await client.post(
        f'{USERS_PREFIX}/me/change-password',
        headers={'Authorization': f'Bearer {tokens["access_token"]}'},
        json={
            'current_password': PRIMARY_USER.password,
            'new_password': NEW_PASSWORD,
        },
    )

    assert response.status_code == 503
    assert response.json() == UNAVAILABLE_BODY
    assert 'redis is down' not in response.text


async def test_refresh_reuse_returns_503_when_redis_is_unavailable(
    client: AsyncClient, failing_redis: None, user_factory: UserFactory
) -> None:
    """Reuse refresh-токена при недоступном Redis отдаёт 503, а не 500."""
    await user_factory(PRIMARY_USER)
    tokens = await _login_tokens(client, PRIMARY_USER)
    rotated = await client.post(
        f'{AUTH_PREFIX}/refresh', json={'refresh_token': tokens['refresh_token']}
    )
    assert rotated.status_code == 200

    reuse = await client.post(
        f'{AUTH_PREFIX}/refresh', json={'refresh_token': tokens['refresh_token']}
    )

    assert reuse.status_code == 503
    assert reuse.json() == UNAVAILABLE_BODY
    assert 'redis is down' not in reuse.text
