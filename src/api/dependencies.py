from typing import Annotated

from fastapi import Depends
from fastapi_fullauth.dependencies import current_user as fullauth_current_user
from fastapi_fullauth.dependencies import get_fullauth
from fastapi_fullauth.exceptions import FORBIDDEN_EXCEPTION
from fastapi_fullauth.fullauth import FullAuth
from fastapi_fullauth.types import UserSchema

# Старшая роль в иерархии: суперпользователь (флаг) > admin > user.
ROLE_ADMIN = 'admin'


async def current_user(
    user: Annotated[UserSchema, Depends(fullauth_current_user)],
) -> UserSchema:
    """Авторизованный пользователь: без валидного access-токена будет 401."""
    return user


async def is_staff(user: UserSchema, fullauth: FullAuth) -> bool:
    """Персонал: роль admin или суперпользователь."""
    if user.is_superuser:
        return True
    roles = await fullauth.adapter.get_user_roles(user.id)
    return ROLE_ADMIN in roles


async def current_staff(
    user: Annotated[UserSchema, Depends(current_user)],
    fullauth: Annotated[FullAuth, Depends(get_fullauth)],
) -> UserSchema:
    """Доступ персонала: роль admin или суперпользователь, иначе 403."""
    if not await is_staff(user, fullauth):
        raise FORBIDDEN_EXCEPTION
    return user


async def current_superuser(
    user: Annotated[UserSchema, Depends(current_user)],
) -> UserSchema:
    """Суперпользователь: только с флагом is_superuser, иначе 403."""
    if not user.is_superuser:
        raise FORBIDDEN_EXCEPTION
    return user
