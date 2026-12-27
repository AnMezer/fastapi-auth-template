from fastapi import APIRouter

from src.services.auth import fullauth

# Auth-ручки fastapi_fullauth под префиксом /auth; версию добавляет main_router.
router = APIRouter(prefix='/auth', tags=['Auth'])
router.include_router(fullauth.auth_router)
