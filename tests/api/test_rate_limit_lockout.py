import pytest
from fastapi import FastAPI
from fastapi_fullauth.adapters import SQLAlchemyAdapter
from fastapi_fullauth.core.tokens import create_blacklist
from fastapi_fullauth.fullauth import FullAuth
from fastapi_fullauth.protection.lockout import create_lockout
from fastapi_fullauth.protection.ratelimit import AuthRateLimiter
from httpx import ASGITransport, AsyncClient, Response

from src.services import auth as auth_service
from tests.data.users import (
    PRIMARY_USER,
    SECOND_USER,
    UNKNOWN_EMAIL,
    WRONG_PASSWORD,
    UserData,
)
from tests.factories import UserFactory

AUTH_PREFIX = '/api/v1/auth'

# Разные IP: rate limit считается по IP, поэтому в lockout-тестах
# каждый запрос идёт со своего адреса и в лимит не упирается.
IP_ONE = '10.0.0.1'
IP_TWO = '10.0.0.2'


@pytest.fixture
def fullauth(adapter: SQLAlchemyAdapter, monkeypatch: pytest.MonkeyPatch) -> FullAuth:
    """FullAuth с настоящими rate limiter и lockout (in-memory бэкенды)."""
    config = auth_service.fullauth.config.model_copy(
        update={
            'BLACKLIST_BACKEND': 'memory',
            'LOCKOUT_BACKEND': 'memory',
            'RATE_LIMIT_BACKEND': 'memory',
        }
    )
    monkeypatch.setattr(auth_service.fullauth, 'lockout', create_lockout(config))
    monkeypatch.setattr(
        auth_service.fullauth, 'auth_rate_limiter', AuthRateLimiter(config)
    )
    monkeypatch.setattr(
        auth_service.fullauth.token_engine, 'blacklist', create_blacklist(config)
    )
    return auth_service.fullauth


def _client_for(app: FastAPI, host: str) -> AsyncClient:
    """HTTP-клиент приложения с заданным IP клиента."""
    return AsyncClient(
        transport=ASGITransport(app=app, client=(host, 12345)),
        base_url='http://testserver',
    )


async def _post_login(
    app: FastAPI, host: str, email: str, password: str
) -> Response:
    """POST /auth/login с заданного IP клиента."""
    async with _client_for(app, host) as client:
        return await client.post(
            f'{AUTH_PREFIX}/login', json={'email': email, 'password': password}
        )


async def _post_register(app: FastAPI, host: str, data: UserData) -> Response:
    """POST /auth/register с заданного IP клиента."""
    async with _client_for(app, host) as client:
        return await client.post(
            f'{AUTH_PREFIX}/register', json=data.as_payload()
        )


def test_protection_is_enabled_and_wired_to_config(fullauth: FullAuth) -> None:
    """Rate limiter и lockout созданы с порогами из конфига FullAuth."""
    config = auth_service.fullauth.config
    lockout = auth_service.fullauth.lockout
    limiter = auth_service.fullauth.auth_rate_limiter

    assert config.LOCKOUT_ENABLED is True
    assert config.AUTH_RATE_LIMIT_ENABLED is True
    assert lockout is not None
    assert lockout.max_attempts == config.MAX_LOGIN_ATTEMPTS
    assert lockout.lockout_seconds == config.LOCKOUT_DURATION_MINUTES * 60

    login_limiter = getattr(limiter, '_limiters', {}).get('login')
    assert login_limiter is not None
    assert login_limiter.max_requests == config.AUTH_RATE_LIMITS.login
    assert login_limiter.window_seconds == config.AUTH_RATE_LIMIT_WINDOW_SECONDS


async def test_login_rate_limit_returns_429_after_limit_requests(
    app: FastAPI, user_factory: UserFactory
) -> None:
    """После лимита попыток логина с одного IP идёт 429 с заголовками лимита."""
    await user_factory(PRIMARY_USER)
    limit = auth_service.fullauth.config.AUTH_RATE_LIMITS.login

    for _ in range(limit):
        response = await _post_login(
            app, IP_ONE, PRIMARY_USER.email, WRONG_PASSWORD
        )
        assert response.status_code == 401

    blocked = await _post_login(
        app, IP_ONE, PRIMARY_USER.email, PRIMARY_USER.password
    )

    # Лимит проверяется до credentials: верный пароль тоже получает 429.
    assert blocked.status_code == 429
    assert blocked.json() == {'detail': 'Too many requests. Try again later.'}
    assert blocked.headers['X-RateLimit-Limit'] == str(limit)
    assert blocked.headers['X-RateLimit-Remaining'] == '0'
    assert int(blocked.headers['Retry-After']) >= 1
    assert int(blocked.headers['X-RateLimit-Reset']) >= 1


async def test_rate_limit_counts_requests_per_ip_not_per_user(
    app: FastAPI, user_factory: UserFactory
) -> None:
    """Лимит общий на IP: смена email его не обнуляет, другой IP не затронут."""
    await user_factory(PRIMARY_USER)
    limit = auth_service.fullauth.config.AUTH_RATE_LIMITS.login

    for index in range(limit):
        response = await _post_login(
            app, IP_ONE, f'unknown-{index}@example.com', WRONG_PASSWORD
        )
        assert response.status_code == 401

    same_ip = await _post_login(
        app, IP_ONE, PRIMARY_USER.email, PRIMARY_USER.password
    )
    assert same_ip.status_code == 429

    other_ip = await _post_login(
        app, IP_TWO, PRIMARY_USER.email, PRIMARY_USER.password
    )
    assert other_ip.status_code == 200


async def test_register_has_its_own_rate_limit_bucket(app: FastAPI) -> None:
    """Бакеты лимитов раздельные: исчерпанный login не блокирует register."""
    config = auth_service.fullauth.config
    login_limit = config.AUTH_RATE_LIMITS.login
    register_limit = config.AUTH_RATE_LIMITS.register

    for _ in range(login_limit):
        response = await _post_login(app, IP_ONE, UNKNOWN_EMAIL, WRONG_PASSWORD)
        assert response.status_code == 401
    blocked_login = await _post_login(
        app, IP_ONE, UNKNOWN_EMAIL, WRONG_PASSWORD
    )
    assert blocked_login.status_code == 429

    for index in range(register_limit):
        response = await _post_register(
            app,
            IP_ONE,
            UserData(
                email=f'new-user-{index}@example.com',
                password=PRIMARY_USER.password,
            ),
        )
        assert response.status_code == 202

    blocked_register = await _post_register(
        app,
        IP_ONE,
        UserData(email='new-user-over@example.com', password=PRIMARY_USER.password),
    )
    assert blocked_register.status_code == 429
    assert blocked_register.headers['X-RateLimit-Limit'] == str(register_limit)


async def test_account_locked_after_max_failed_attempts(
    app: FastAPI, user_factory: UserFactory
) -> None:
    """После порога неудач верный пароль получает 401: аккаунт заблокирован."""
    await user_factory(PRIMARY_USER)
    max_attempts = auth_service.fullauth.config.MAX_LOGIN_ATTEMPTS

    for index in range(max_attempts):
        # Свой IP на попытку: rate limit не мешает набрать порог lockout.
        response = await _post_login(
            app, f'10.0.1.{index}', PRIMARY_USER.email, WRONG_PASSWORD
        )
        assert response.status_code == 401

    locked = await _post_login(
        app, IP_ONE, PRIMARY_USER.email, PRIMARY_USER.password
    )

    assert locked.status_code == 401
    assert locked.json() == {'detail': 'Could not validate credentials'}


async def test_lockout_is_per_account_and_hides_its_state(
    app: FastAPI, user_factory: UserFactory
) -> None:
    """Блокировка висит на аккаунте, ответ неотличим от неверного пароля."""
    await user_factory(PRIMARY_USER)
    await user_factory(SECOND_USER)
    max_attempts = auth_service.fullauth.config.MAX_LOGIN_ATTEMPTS

    for index in range(max_attempts):
        response = await _post_login(
            app, f'10.0.2.{index}', PRIMARY_USER.email, WRONG_PASSWORD
        )
        assert response.status_code == 401

    locked = await _post_login(
        app, IP_ONE, PRIMARY_USER.email, PRIMARY_USER.password
    )
    wrong_password = await _post_login(
        app, IP_ONE, SECOND_USER.email, WRONG_PASSWORD
    )

    assert locked.status_code == 401
    assert locked.json() == wrong_password.json() == {
        'detail': 'Could not validate credentials'
    }

    # Другой аккаунт с того же IP не заблокирован.
    other_user = await _post_login(
        app, IP_ONE, SECOND_USER.email, SECOND_USER.password
    )
    assert other_user.status_code == 200


async def test_successful_login_resets_failed_attempts(
    app: FastAPI, user_factory: UserFactory
) -> None:
    """Успешный логин обнуляет счётчик неудач и не даёт аккаунту заблокироваться."""
    await user_factory(PRIMARY_USER)
    max_attempts = auth_service.fullauth.config.MAX_LOGIN_ATTEMPTS

    for index in range(max_attempts - 1):
        response = await _post_login(
            app, f'10.0.3.{index}', PRIMARY_USER.email, WRONG_PASSWORD
        )
        assert response.status_code == 401

    success = await _post_login(
        app, IP_ONE, PRIMARY_USER.email, PRIMARY_USER.password
    )
    assert success.status_code == 200

    for index in range(max_attempts - 1):
        response = await _post_login(
            app, f'10.0.4.{index}', PRIMARY_USER.email, WRONG_PASSWORD
        )
        assert response.status_code == 401

    again = await _post_login(
        app, IP_TWO, PRIMARY_USER.email, PRIMARY_USER.password
    )
    assert again.status_code == 200


async def test_lockout_shares_counter_across_email_case(
    app: FastAPI, user_factory: UserFactory
) -> None:
    """Счётчик неудач общий для регистра email: смена регистра не сбрасывает его."""
    await user_factory(PRIMARY_USER)
    max_attempts = auth_service.fullauth.config.MAX_LOGIN_ATTEMPTS

    for index in range(max_attempts):
        email = PRIMARY_USER.email.upper() if index % 2 else PRIMARY_USER.email
        response = await _post_login(
            app, f'10.0.5.{index}', email, WRONG_PASSWORD
        )
        assert response.status_code == 401

    locked = await _post_login(
        app, IP_ONE, PRIMARY_USER.email, PRIMARY_USER.password
    )
    assert locked.status_code == 401
