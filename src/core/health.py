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


async def check_database() -> bool:
    """Проверяет БД запросом SELECT 1 с таймаутом; ошибка только логируется."""
    try:
        async with asyncio.timeout(CHECK_TIMEOUT_SECONDS):
            async with async_engine.connect() as connection:
                await connection.execute(_DB_CHECK_QUERY)
    except Exception:
        logger.exception(
            'Проверка БД не прошла', extra={'event': 'health.db_unavailable'}
        )
        return False
    return True


async def check_redis() -> bool:
    """Проверяет Redis запросом PING с таймаутом; без REDIS_ENABLED — ok."""
    redis_url = settings.redis_url
    if redis_url is None:
        return True

    try:
        async with asyncio.timeout(CHECK_TIMEOUT_SECONDS):
            async with Redis.from_url(
                redis_url,
                socket_connect_timeout=CHECK_TIMEOUT_SECONDS,
                socket_timeout=CHECK_TIMEOUT_SECONDS,
            ) as client:
                await client.ping()
    except Exception:
        logger.exception(
            'Проверка Redis не прошла', extra={'event': 'health.redis_unavailable'}
        )
        return False
    return True
