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


async def current_admin(
    user: Annotated[UserSchema, Depends(current_user)],
    fullauth: Annotated[FullAuth, Depends(get_fullauth)],
) -> UserSchema:
    """Администратор по старшей роли: роль admin или суперпользователь, иначе 403."""
    if user.is_superuser:
        return user
    roles = await fullauth.adapter.get_user_roles(user.id)
    if ROLE_ADMIN not in roles:
        raise FORBIDDEN_EXCEPTION
    return user


async def current_superuser(
    user: Annotated[UserSchema, Depends(current_user)],
) -> UserSchema:
    """Суперпользователь: только с флагом is_superuser, иначе 403."""
    if not user.is_superuser:
        raise FORBIDDEN_EXCEPTION
    return user
