import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi_fullauth.adapters import SQLAlchemyAdapter
from fastapi_fullauth.config import FullAuthConfig
from fastapi_fullauth.exceptions import UserAlreadyExistsError
from fastapi_fullauth.fullauth import FullAuth
from fastapi_fullauth.utils import create_superuser

from src.core.config import settings
from src.core.db import async_engine, session_maker
from src.core.logging import configure_logging
from src.exceptions import register_exception_handlers
from src.models.user import RefreshToken, Role, User, UserRole

configure_logging()

logger = logging.getLogger('uvicorn.error')

adapter = SQLAlchemyAdapter(
    session_maker=session_maker,
    user_model=User,
    refresh_token_model=RefreshToken,
    role_model=Role,
    user_role_model=UserRole,
)


def _auth_config() -> FullAuthConfig:
    """Собирает конфиг FullAuth; при включённом Redis включает его бэкенды."""
    if not settings.redis_enabled:
        return FullAuthConfig(SECRET_KEY=settings.secret_key)
    return FullAuthConfig(
        SECRET_KEY=settings.secret_key,
        REDIS_URL=settings.redis_url,
        BLACKLIST_BACKEND='redis',
        LOCKOUT_BACKEND='redis',
        RATE_LIMIT_BACKEND='redis',
    )


fullauth = FullAuth(adapter=adapter, config=_auth_config())


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    if settings.create_superuser:
        try:
            await create_superuser(
                adapter=adapter,
                email=settings.superuser_email,
                password=settings.superuser_password,
            )
            logger.info('Superuser created successfully.')
        except UserAlreadyExistsError:
            logger.info('Superuser already exists.')
        except Exception as e:
            logger.exception(f'Failed to create superuser: {e}')

    yield

    await async_engine.dispose()


app = FastAPI(lifespan=lifespan)

register_exception_handlers(app)

fullauth.init_app(app, include_routers=['auth'])
