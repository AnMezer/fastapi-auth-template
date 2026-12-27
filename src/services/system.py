from fastapi_fullauth.adapters import SQLAlchemyAdapter
from fastapi_fullauth.exceptions import UserAlreadyExistsError
from fastapi_fullauth.utils import create_superuser

from src.core.logging import get_logger

logger = get_logger(__name__)


async def ensure_superuser(
    adapter: SQLAlchemyAdapter, email: str, password: str
) -> bool:
    """Создаёт суперпользователя, если его ещё нет; ошибки только логирует."""
    try:
        await create_superuser(adapter=adapter, email=email, password=password)
    except UserAlreadyExistsError:
        logger.info(
            'Суперпользователь уже существует', extra={'event': 'superuser.exists'}
        )
        return False
    except Exception:
        logger.exception(
            'Не удалось создать суперпользователя',
            extra={'event': 'superuser.create_failed'},
        )
        return False
    logger.info('Суперпользователь создан', extra={'event': 'superuser.created'})
    return True
