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


@pytest.fixture(autouse=True)
def _reset_redis_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """Сбрасывает кэш Redis-клиента, состояние ошибок и счётчики фейка."""
    monkeypatch.setattr(health, '_redis_client', None)
    monkeypatch.setattr(health, '_redis_url', None)
    monkeypatch.setattr(health, '_last_errors', {})
    _FakeRedis.created = 0
    _FakeRedis.last_url = None
    _FakeRedis.last_kwargs = {}
    _FakeRedis.last_instance = None


class _FailingEngine:
    """Заглушка движка: connect() падает как при недоступной БД."""

    def connect(self) -> None:
        """Имитирует отказ подключения к БД."""
        raise OperationalError('SELECT 1', {}, Exception('connection refused'))


class _FakeRedis:
    """Клиент Redis-заглушка."""

    fail: bool = False
    closed: bool = False
    created: ClassVar[int] = 0
    last_url: ClassVar[str | None] = None
    last_kwargs: ClassVar[dict[str, object]] = {}
    last_instance: ClassVar['_FakeRedis | None'] = None

    @classmethod
    def from_url(cls, url: str, **kwargs: object) -> '_FakeRedis':
        """Возвращает заглушку и запоминает url и таймауты."""
        cls.created += 1
        cls.last_url = url
        cls.last_kwargs = kwargs
        cls.last_instance = cls()
        return cls.last_instance

    async def ping(self) -> bool:
        """Имитирует ответ Redis или ошибку подключения."""
        if self.fail:
            raise RedisConnectionError('connection refused')
        return True

    async def aclose(self) -> None:
        """Отмечает закрытие клиента."""
        self.closed = True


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


async def test_health_repeats_error_without_traceback(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Повтор той же ошибки health-check пишется одной строкой без трейсбэка."""
    configure_logging(level='INFO', output='console')
    monkeypatch.setattr(settings, 'redis_enabled', False)
    monkeypatch.setattr(health, 'async_engine', _FailingEngine())

    first = await client.get('/health')
    first_output = capsys.readouterr().out
    second = await client.get('/health')
    second_output = capsys.readouterr().out

    assert first.status_code == 503
    assert 'Traceback (most recent call last)' in first_output
    assert second.status_code == 503
    assert 'WARNING' in second_output
    assert 'health.db_unavailable' in second_output
    assert 'Traceback (most recent call last)' not in second_output


async def test_health_reports_error_with_traceback_after_recovery(
    client: AsyncClient,
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """После успешной проверки новая ошибка снова пишется с трейсбэком."""
    configure_logging(level='INFO', output='console')
    monkeypatch.setattr(settings, 'redis_enabled', False)
    monkeypatch.setattr(health, 'async_engine', _FailingEngine())
    first = await client.get('/health')
    capsys.readouterr()
    monkeypatch.setattr(health, 'async_engine', engine)
    ok = await client.get('/health')
    capsys.readouterr()
    monkeypatch.setattr(health, 'async_engine', _FailingEngine())
    third = await client.get('/health')
    third_output = capsys.readouterr().out

    assert first.status_code == 503
    assert ok.status_code == 200
    assert third.status_code == 503
    assert 'Traceback (most recent call last)' in third_output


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


async def test_health_reuses_redis_client(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Повторный health-check переиспользует один клиент Redis."""
    monkeypatch.setattr(settings, 'redis_enabled', True)
    monkeypatch.setattr(settings, 'redis_password', 'secret')
    monkeypatch.setattr(health, 'Redis', _FakeRedis)

    first = await client.get('/health')
    second = await client.get('/health')

    assert first.status_code == 200
    assert second.status_code == 200
    assert _FakeRedis.created == 1


async def test_close_redis_closes_cached_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """close_redis закрывает созданный клиент и сбрасывает кэш."""
    monkeypatch.setattr(settings, 'redis_enabled', True)
    monkeypatch.setattr(settings, 'redis_password', 'secret')
    monkeypatch.setattr(health, 'Redis', _FakeRedis)

    assert await health.check_redis() is True
    redis_client = _FakeRedis.last_instance
    await health.close_redis()

    assert redis_client is not None
    assert redis_client.closed is True
    assert health._redis_client is None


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
