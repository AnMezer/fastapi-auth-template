import asyncio

from fastapi import APIRouter, Response, status

from src.core.config import settings
from src.core.health import check_database, check_redis
from src.schemas.health import HealthResponse

# Технические (служебные) ручки: health-check и другая диагностика.
router = APIRouter(tags=['System'])


@router.get(
    '/health',
    response_model=HealthResponse,
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {'model': HealthResponse}},
    summary='Проверка доступности сервиса',
)
async def health(response: Response) -> HealthResponse:
    """Health-check: БД через SELECT 1 и Redis через PING, если он включён."""
    checks = [check_database()]
    if settings.redis_enabled:
        checks.append(check_redis())
    healthy = all(await asyncio.gather(*checks))
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthResponse(status='ok' if healthy else 'unavailable')
