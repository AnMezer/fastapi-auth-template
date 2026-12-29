from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI, HTTPException, status
from fastapi_fullauth.exceptions import (
    AuthenticationError,
    AuthorizationError,
    FullAuthError,
    InvalidPasswordError,
    UserAlreadyExistsError,
    UserNotFoundError,
)
from httpx import ASGITransport, AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from sqlalchemy.exc import (
    IntegrityError,
    InterfaceError,
    OperationalError,
    SQLAlchemyError,
)

from src.core.logging import configure_logging
from src.exceptions import APIError, register_exception_handlers


class _DemoNotFoundError(APIError):
    """Демо-доменная ошибка для проверки api_error_handler."""

    def __init__(self) -> None:
        """Инициализирует ошибку «объект не найден» с кодом 404."""
        super().__init__(status.HTTP_404_NOT_FOUND, 'Объект не найден')


_ERRORS: dict[str, Exception] = {
    'api_not_found': _DemoNotFoundError(),
    'integrity': IntegrityError('INSERT INTO t', {}, Exception('duplicate key')),
    'operational': OperationalError('SELECT 1', {}, Exception('connection refused')),
    'interface': InterfaceError('SELECT 1', {}, Exception('connection closed')),
    'db': SQLAlchemyError('boom'),
    'redis': RedisConnectionError('redis down'),
    'redis_timeout': RedisTimeoutError('redis timeout'),
    'unhandled': RuntimeError('boom'),
    'auth_not_found': UserNotFoundError('no such user'),
    'auth_bad_password': InvalidPasswordError('password is too short'),
    'auth_credentials': AuthenticationError('bad credentials'),
    'auth_exists': UserAlreadyExistsError('email taken'),
    'auth_forbidden': AuthorizationError('forbidden'),
    'auth_generic': FullAuthError('generic auth failure'),
}


@pytest.fixture
def error_app() -> FastAPI:
    """Приложение с хендлерами и маршрутами, поднимающими ошибки."""
    app = FastAPI()
    register_exception_handlers(app)

    @app.get('/errors/{kind}')
    async def raise_error(kind: str) -> None:
        """Поднимает заготовленное исключение по ключу из _ERRORS."""
        raise _ERRORS[kind]

    @app.get('/not-found')
    async def raise_http_exception() -> None:
        """Бросает HTTPException напрямую, как это делают ручки приложения."""
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Объект не найден')

    return app


@pytest.fixture
async def client(error_app: FastAPI) -> AsyncIterator[AsyncClient]:
    """HTTP-клиент поверх тестового приложения (без проброса исключений)."""
    transport = ASGITransport(app=error_app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url='http://test') as http_client:
        yield http_client


async def test_http_exception_is_not_intercepted(client: AsyncClient) -> None:
    """Свой HTTPException отдаётся как обычно — хендлеры его не перехватывают."""
    response = await client.get('/not-found')

    assert response.status_code == 404
    assert response.json() == {'detail': 'Объект не найден'}


async def test_api_error_is_rendered_with_status_and_message(
    client: AsyncClient,
) -> None:
    """APIError (и его наследники) → ответ с кодом и сообщением в detail."""
    response = await client.get('/errors/api_not_found')

    assert response.status_code == 404
    assert response.json() == {'detail': 'Объект не найден'}


async def test_integrity_error_is_conflict_without_db_details(
    client: AsyncClient,
) -> None:
    """IntegrityError → 409, внутренние детали БД в ответ не попадают."""
    response = await client.get('/errors/integrity')

    assert response.status_code == 409
    assert response.json() == {'detail': 'Конфликт данных'}
    assert 'duplicate' not in response.text


async def test_sqlalchemy_error_is_generic_500(client: AsyncClient) -> None:
    """SQLAlchemyError → 500 с заглушкой, текст ошибки не утекает."""
    response = await client.get('/errors/db')

    assert response.status_code == 500
    assert response.json() == {'detail': 'Внутренняя ошибка сервера'}
    assert 'boom' not in response.text


async def test_operational_error_is_503_without_db_details(
    client: AsyncClient,
) -> None:
    """OperationalError → 503, SQL и текст ошибки клиенту не утекают."""
    response = await client.get('/errors/operational')

    assert response.status_code == 503
    assert response.json() == {'detail': 'Сервис временно недоступен'}
    assert 'connection refused' not in response.text
    assert 'SELECT 1' not in response.text


async def test_interface_error_is_503(client: AsyncClient) -> None:
    """InterfaceError (порванное соединение) → 503 без деталей."""
    response = await client.get('/errors/interface')

    assert response.status_code == 503
    assert response.json() == {'detail': 'Сервис временно недоступен'}


async def test_redis_errors_are_503_without_details(
    client: AsyncClient, capsys: pytest.CaptureFixture[str]
) -> None:
    """Ошибка и таймаут Redis -> 503 с заглушкой и событием redis.unavailable."""
    configure_logging(level='INFO', output='console')

    connection = await client.get('/errors/redis')
    timeout = await client.get('/errors/redis_timeout')

    assert connection.status_code == 503
    assert connection.json() == {'detail': 'Сервис временно недоступен'}
    assert 'redis down' not in connection.text
    assert timeout.status_code == 503
    assert timeout.json() == {'detail': 'Сервис временно недоступен'}
    assert 'redis timeout' not in timeout.text
    output = capsys.readouterr().out
    assert 'ERROR' in output
    assert 'redis.unavailable' in output


async def test_unhandled_error_is_generic_500(client: AsyncClient) -> None:
    """Непредвиденное исключение → 500 с заглушкой."""
    response = await client.get('/errors/unhandled')

    assert response.status_code == 500
    assert response.json() == {'detail': 'Внутренняя ошибка сервера'}
    assert 'boom' not in response.text


async def test_fullauth_errors_are_mapped_to_http(client: AsyncClient) -> None:
    """Исключения fastapi_fullauth вне его роутеров дают 404/422/401."""
    not_found = await client.get('/errors/auth_not_found')
    bad_password = await client.get('/errors/auth_bad_password')
    credentials = await client.get('/errors/auth_credentials')

    assert not_found.status_code == 404
    assert bad_password.status_code == 422
    assert bad_password.json() == {'detail': 'password is too short'}
    assert credentials.status_code == 401
    assert credentials.headers['WWW-Authenticate'] == 'Bearer'


async def test_fullauth_error_branches_are_mapped_to_http(
    client: AsyncClient,
) -> None:
    """UserAlreadyExists -> 409, Authorization -> 403, прочий FullAuthError -> 400."""
    exists = await client.get('/errors/auth_exists')
    forbidden = await client.get('/errors/auth_forbidden')
    generic = await client.get('/errors/auth_generic')

    assert exists.status_code == 409
    assert exists.json() == {'detail': 'Пользователь уже существует'}
    assert forbidden.status_code == 403
    assert forbidden.json() == {'detail': 'Недостаточно прав'}
    assert generic.status_code == 400
    assert generic.json() == {'detail': 'Некорректный запрос'}


async def test_errors_are_logged_with_events(
    capsys: pytest.CaptureFixture[str], client: AsyncClient
) -> None:
    """Ошибка БД — ERROR (db.error) с трейсбэком, fullauth — WARNING (auth.error)."""
    configure_logging(level='INFO', output='console')

    await client.get('/errors/api_not_found')
    await client.get('/errors/db')
    await client.get('/errors/auth_not_found')

    output = capsys.readouterr().out
    lines = output.strip().splitlines()

    assert any('WARNING' in line and 'api.error' in line for line in lines)
    assert any('ERROR' in line and 'db.error' in line for line in lines)
    assert any('WARNING' in line and 'auth.error' in line for line in lines)
    assert 'Traceback (most recent call last)' in output
    assert 'SQLAlchemyError: boom' in output


async def test_db_unavailable_is_logged_with_event(
    capsys: pytest.CaptureFixture[str], client: AsyncClient
) -> None:
    """Недоступная БД пишется как ERROR с событием db.unavailable."""
    configure_logging(level='INFO', output='console')

    await client.get('/errors/operational')

    output = capsys.readouterr().out
    assert 'ERROR' in output
    assert 'db.unavailable' in output
    assert 'Traceback (most recent call last)' in output
