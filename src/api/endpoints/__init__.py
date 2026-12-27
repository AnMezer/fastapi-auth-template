from fastapi import APIRouter

from src.api.endpoints import auth, users
from src.core.config import settings

# Все бизнес-ручки под общим префиксом версии API (env API_PREFIX).
main_router = APIRouter(prefix=settings.api_prefix)
main_router.include_router(auth.router)
main_router.include_router(users.router)
