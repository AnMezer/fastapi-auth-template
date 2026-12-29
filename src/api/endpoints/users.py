from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.routing import APIRoute
from fastapi_fullauth.types import UserSchema

from src.api.dependencies import (
    current_staff,
    current_superuser,
    current_user,
    is_staff,
)
from src.core.db import DBSession
from src.exceptions.users import UserNotFoundError
from src.models.user import User
from src.schemas.user import UserPublicRead, UserRead, UserUpdate
from src.services.auth import fullauth, users_crud

# Ручки пользователя под префиксом /users; версию API добавляет main_router.
router = APIRouter(prefix='/users', tags=['Users'])


def _library_route(path: str) -> APIRoute:
    """Находит маршрут штатного profile_router по пути."""
    for route in fullauth.profile_router.routes:
        if isinstance(route, APIRoute) and route.path == path:
            return route
    raise LookupError(f'Маршрут {path} не найден в profile_router')


@router.get('/me', response_model=UserRead)
async def read_me(user: Annotated[UserSchema, Depends(current_user)]) -> UserSchema:
    """Профиль текущего пользователя."""
    return user


@router.get('/all', response_model=list[UserRead])
async def read_all_users(
    session: DBSession,
    _staff: Annotated[UserSchema, Depends(current_staff)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[User]:
    """Список пользователей для персонала: постранично, limit до 100."""
    return await users_crud.get_all(session, limit=limit, offset=offset)


@router.get('/{user_id}', response_model=UserRead | UserPublicRead)
async def read_user(
    user_id: UUID,
    current: Annotated[UserSchema, Depends(current_user)],
) -> UserRead | UserPublicRead:
    """Профиль по id: свой id и персоналу целиком, остальным только id."""
    is_self = user_id == current.id
    target = current if is_self else await users_crud.get(user_id)
    if target is None:
        raise UserNotFoundError()
    if is_self or await is_staff(current):
        return UserRead.model_validate(target)
    return UserPublicRead(id=target.id)


@router.patch('/{user_id}', response_model=UserRead)
async def update_user(
    user_id: UUID,
    payload: UserUpdate,
    current: Annotated[UserSchema, Depends(current_superuser)],
) -> UserSchema:
    """Меняет email и флаги пользователя: только суперпользователь."""
    if user_id == current.id and payload.is_active is False:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, 'Нельзя деактивировать собственный аккаунт'
        )
    if await users_crud.get(user_id) is None:
        raise UserNotFoundError()
    return await users_crud.update(user_id, payload.model_dump(exclude_unset=True))


@router.delete('/{user_id}', status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: UUID,
    current: Annotated[UserSchema, Depends(current_superuser)],
) -> None:
    """Удаляет пользователя: только суперпользователь и не себя."""
    if user_id == current.id:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, 'Нельзя удалить собственный аккаунт'
        )
    if await users_crud.get(user_id) is None:
        raise UserNotFoundError()
    await users_crud.delete(user_id)


# Штатный обработчик смены пароля из fastapi_fullauth, перепривязанный на наш путь.
_change_password = _library_route('/change-password')
router.add_api_route(
    '/me/change-password',
    _change_password.endpoint,
    methods=sorted(_change_password.methods or ()),
    response_model=_change_password.response_model,
    status_code=_change_password.status_code,
    description=_change_password.description,
    summary=_change_password.summary,
    responses=_change_password.responses,
    openapi_extra=_change_password.openapi_extra,
    name='change_password',
)
