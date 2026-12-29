import asyncio
from typing import ClassVar

import pytest
from httpx import AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine

from src.core import health
from src.core.config import settings
from src.core.logging import configure_logging


@pytest.fixture(autouse=True)
def _test_engine(engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch) -> None:
    """Направляет health-check на тестовую БД вместо движка из настроек."""
    monkeypatch.setattr(health, 'async_engine', engine)


class _FailingEngine:
    """Заглушка движка: connect() падает как при недоступной БД."""

    def connect(self) -> None:
        """Имитирует отказ подключения к БД."""
        raise OperationalError('SELECT 1', {}, Exception('connection refused'))


class _FakeRedis:
    """Клиент Redis-заглушка."""

    fail: bool = False
    last_url: ClassVar[str | None] = None
    last_kwargs: ClassVar[dict[str, object]] = {}

    @classmethod
    def from_url(cls, url: str, **kwargs: object) -> '_FakeRedis':
        """Возвращает заглушку и запоминает url и таймауты."""
        cls.last_url = url
        cls.last_kwargs = kwargs
        return cls()

    async def __aenter__(self) -> '_FakeRedis':
        """Вход в async with."""
        return self

    async def __aexit__(self, *args: object) -> None:
        """Выход из async with: закрывать нечего."""

    async def ping(self) -> bool:
        """Имитирует ответ Redis или ошибку подключения."""
        if self.fail:
            raise RedisConnectionError('connection refused')
        return True


class _FailingRedis(_FakeRedis):
    """Клиент-заглушка: PING падает как при недоступном Redis."""

    fail = True


class _ForbiddenRedis:
    """Заглушка Redis: создание клиента при выключенном Redis - ошибка теста."""

    @classmethod
    def from_url(cls, url: str, **kwargs: object) -> object:
        """Падает, если health-check пытается создать клиент Redis."""
        raise AssertionError('Redis client must not be created')


class _SlowConnection:
    """Соединение-заглушка: execute висит дольше таймаута health-check."""

    async def __aenter__(self) -> '_SlowConnection':
        """Возвращает само соединение."""
        return self

    async def __aexit__(self, *args: object) -> None:
        """Выход из контекста без подавления ошибок."""

    async def execute(self, statement: object) -> None:
        """Имитирует зависший запрос к БД."""
        await asyncio.sleep(30)


class _SlowEngine:
    """Движок-заглушка: connect возвращает зависшее соединение."""

    def connect(self) -> _SlowConnection:
        """Возвращает соединение, которое зависает на execute."""
        return _SlowConnection()


class _SlowRedis(_FakeRedis):
    """Клиент Redis-заглушка: PING висит дольше таймаута health-check."""

    async def ping(self) -> bool:
        """Имитирует зависший PING."""
        await asyncio.sleep(30)
        return True


SLOW_TIMEOUT_SECONDS = 0.05


async def test_health_ok_when_db_available(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Живая БД без Redis: 200 и статус ok."""
    monkeypatch.setattr(settings, 'redis_enabled', False)

    response = await client.get('/health')

    assert response.status_code == 200
    assert response.json() == {'status': 'ok'}


async def test_health_returns_503_when_db_unavailable(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Упавшая БД: 503, без деталей в ответе, ошибка в логе."""
    configure_logging(level='INFO', output='console')
    monkeypatch.setattr(settings, 'redis_enabled', False)
    monkeypatch.setattr(health, 'async_engine', _FailingEngine())

    response = await client.get('/health')

    assert response.status_code == 503
    assert response.json() == {'status': 'unavailable'}
    assert 'connection refused' not in response.text
    assert 'SELECT 1' not in response.text

    output = capsys.readouterr().out
    assert 'ERROR' in output
    assert 'health.db_unavailable' in output


async def test_health_ok_when_redis_available(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REDIS_ENABLED=True и PING отвечает: 200, клиент получает URL и таймауты."""
    monkeypatch.setattr(settings, 'redis_enabled', True)
    monkeypatch.setattr(settings, 'redis_password', 'secret')
    monkeypatch.setattr(health, 'Redis', _FakeRedis)

    response = await client.get('/health')

    assert response.status_code == 200
    assert response.json() == {'status': 'ok'}
    assert _FakeRedis.last_url == settings.redis_url
    assert _FakeRedis.last_kwargs == {
        'socket_connect_timeout': health.CHECK_TIMEOUT_SECONDS,
        'socket_timeout': health.CHECK_TIMEOUT_SECONDS,
    }


async def test_health_returns_503_when_redis_unavailable(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Недоступный Redis: 503, без деталей в ответе, ошибка в логе."""
    configure_logging(level='INFO', output='console')
    monkeypatch.setattr(settings, 'redis_enabled', True)
    monkeypatch.setattr(settings, 'redis_password', 'secret')
    monkeypatch.setattr(health, 'Redis', _FailingRedis)

    response = await client.get('/health')

    assert response.status_code == 503
    assert response.json() == {'status': 'unavailable'}
    assert 'connection refused' not in response.text

    output = capsys.readouterr().out
    assert 'ERROR' in output
    assert 'health.redis_unavailable' in output


async def test_health_returns_503_when_db_check_times_out(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Зависшая проверка БД обрывается по таймауту: 503 и событие db_unavailable."""
    configure_logging(level='INFO', output='console')
    monkeypatch.setattr(settings, 'redis_enabled', False)
    monkeypatch.setattr(health, 'async_engine', _SlowEngine())
    monkeypatch.setattr(health, 'CHECK_TIMEOUT_SECONDS', SLOW_TIMEOUT_SECONDS)

    response = await client.get('/health')

    assert response.status_code == 503
    assert response.json() == {'status': 'unavailable'}
    output = capsys.readouterr().out
    assert 'health.db_unavailable' in output


async def test_health_returns_503_when_redis_check_times_out(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Зависший PING обрывается по таймауту: 503 и событие redis_unavailable."""
    configure_logging(level='INFO', output='console')
    monkeypatch.setattr(settings, 'redis_enabled', True)
    monkeypatch.setattr(settings, 'redis_password', 'secret')
    monkeypatch.setattr(health, 'Redis', _SlowRedis)
    monkeypatch.setattr(health, 'CHECK_TIMEOUT_SECONDS', SLOW_TIMEOUT_SECONDS)

    response = await client.get('/health')

    assert response.status_code == 503
    assert response.json() == {'status': 'unavailable'}
    output = capsys.readouterr().out
    assert 'health.redis_unavailable' in output


async def test_health_skips_redis_when_disabled(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REDIS_ENABLED=False: health-check к Redis не обращается."""
    monkeypatch.setattr(settings, 'redis_enabled', False)
    monkeypatch.setattr(health, 'Redis', _ForbiddenRedis)

    response = await client.get('/health')

    assert response.status_code == 200
    assert response.json() == {'status': 'ok'}


async def test_health_rejects_non_get_method(client: AsyncClient) -> None:
    """Другие методы на /health не поддерживаются (405)."""
    response = await client.post('/health')

    assert response.status_code == 405
