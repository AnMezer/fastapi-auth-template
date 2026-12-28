from uuid import UUID

from fastapi_fullauth.core.crypto import ahash_password
from fastapi_fullauth.exceptions import UserAlreadyExistsError
from fastapi_fullauth.types import CreateUserSchema, UserSchema

from src.core.logging import get_logger
from src.exceptions.users import UserNotFoundError
from src.services.auth import adapter, fullauth

logger = get_logger(__name__)

_ALLOWED_ROLES = ('admin', 'user')


def _parse_user_id(user_id: UUID | str) -> UUID:
    """Приводит id пользователя к UUID или бросает ValueError."""
    if isinstance(user_id, UUID):
        return user_id
    try:
        return UUID(user_id)
    except ValueError as exc:
        raise ValueError(f'Некорректный id пользователя: {user_id!r}') from exc


async def _get_user_by_id(user_id: UUID | str) -> UserSchema:
    """Находит пользователя по id или бросает UserNotFoundError."""
    user = await adapter.get_user_by_id(_parse_user_id(user_id))
    if user is None:
        logger.warning('Пользователь не найден', extra={'event': 'user.not_found'})
        raise UserNotFoundError()
    return user


async def create_user(email: str, password: str) -> UserSchema:
    """Создаёт пользователя с хешированным паролем и возвращает его."""
    data = CreateUserSchema(email=email, password=password)
    fullauth.password_validator.validate(password)
    hashed_password = await ahash_password(password)
    try:
        user = await adapter.create_user(data, hashed_password=hashed_password)
    except UserAlreadyExistsError:
        logger.warning(
            'Пользователь с таким email уже существует',
            extra={'event': 'user.exists'},
        )
        raise
    logger.info(
        'Пользователь создан',
        extra={'event': 'user.created', 'user_id': str(user.id)},
    )
    return user


async def assign_role(user_id: UUID | str, role: str) -> UserSchema:
    """Выдаёт пользователю роль admin или user по id."""
    if role not in _ALLOWED_ROLES:
        raise ValueError(
            f'Неизвестная роль {role!r}; допустимо: {", ".join(_ALLOWED_ROLES)}'
        )
    user = await _get_user_by_id(user_id)
    await adapter.assign_role(user.id, role)
    logger.info(
        'Роль выдана',
        extra={
            'event': 'user.role_assigned',
            'user_id': str(user.id),
            'role': role,
        },
    )
    return user


async def set_superuser(user_id: UUID | str, enabled: bool = True) -> UserSchema:
    """Включает или выключает флаг суперпользователя по id."""
    user = await _get_user_by_id(user_id)
    updated = await adapter.update_user(user.id, {'is_superuser': enabled})
    logger.info(
        'Флаг суперпользователя изменён',
        extra={
            'event': 'user.superuser_updated',
            'user_id': str(user.id),
            'is_superuser': enabled,
        },
    )
    return updated
