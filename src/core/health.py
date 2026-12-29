import asyncio

from redis.asyncio import Redis
from sqlalchemy import text

from src.core.config import settings
from src.core.db import async_engine
from src.core.logging import get_logger

logger = get_logger(__name__)

# Короткий таймаут: health-check не должен висеть дольше, чем ждёт оркестратор.
CHECK_TIMEOUT_SECONDS = 3.0

_DB_CHECK_QUERY = text('SELECT 1')
_redis_client: Redis | None = None
_redis_url: str | None = None
# Последний текст ошибки по каждой проверке: повтор пишется без трейсбэка.
_last_errors: dict[str, str] = {}


def _log_unavailable(key: str, event: str, message: str, exc: Exception) -> None:
    """Пишет ошибку проверки: первый раз с трейсбэком, повтор кратко."""
    signature = f'{type(exc).__name__}: {exc}'
    if _last_errors.get(key) == signature:
        logger.warning(message, extra={'event': event, 'service': key})
        return
    _last_errors[key] = signature
    logger.error(
        message,
        extra={'event': event, 'service': key},
        exc_info=exc,
    )


def _get_redis_client(redis_url: str) -> Redis:
    """Возвращает переиспользуемый клиент Redis для заданного URL."""
    global _redis_client, _redis_url
    if _redis_client is None or _redis_url != redis_url:
        _redis_client = Redis.from_url(
            redis_url,
            socket_connect_timeout=CHECK_TIMEOUT_SECONDS,
            socket_timeout=CHECK_TIMEOUT_SECONDS,
        )
        _redis_url = redis_url
    return _redis_client


async def close_redis() -> None:
    """Закрывает переиспользуемый клиент Redis, если он создан."""
    global _redis_client, _redis_url
    if _redis_client is not None:
        await _redis_client.aclose()
    _redis_client = None
    _redis_url = None


async def check_database() -> bool:
    """Проверяет БД запросом SELECT 1 с таймаутом; ошибка только логируется."""
    try:
        async with asyncio.timeout(CHECK_TIMEOUT_SECONDS):
            async with async_engine.connect() as connection:
                await connection.execute(_DB_CHECK_QUERY)
    except Exception as exc:
        _log_unavailable('db', 'health.db_unavailable', 'Проверка БД не прошла', exc)
        return False
    _last_errors.pop('db', None)
    return True


async def check_redis() -> bool:
    """Проверяет Redis запросом PING с таймаутом; без REDIS_ENABLED — ok."""
    redis_url = settings.redis_url
    if redis_url is None:
        _last_errors.pop('redis', None)
        return True

    try:
        async with asyncio.timeout(CHECK_TIMEOUT_SECONDS):
            await _get_redis_client(redis_url).ping()
    except Exception as exc:
        _log_unavailable(
            'redis', 'health.redis_unavailable', 'Проверка Redis не прошла', exc
        )
        return False
    _last_errors.pop('redis', None)
    return True
