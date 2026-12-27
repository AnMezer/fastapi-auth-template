from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.routing import APIRoute
from fastapi_fullauth.dependencies import get_fullauth
from fastapi_fullauth.fullauth import FullAuth
from fastapi_fullauth.types import UserSchema

from src.api.dependencies import current_user, is_staff
from src.schemas.user import UserPublicRead, UserRead
from src.services.auth import fullauth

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


@router.get('/{user_id}', response_model=UserRead | UserPublicRead)
async def read_user(
    user_id: UUID,
    current: Annotated[UserSchema, Depends(current_user)],
    auth: Annotated[FullAuth, Depends(get_fullauth)],
) -> UserRead | UserPublicRead:
    """Профиль по id: свой id и персоналу целиком, остальным только id."""
    is_self = user_id == current.id
    target = current if is_self else await auth.adapter.get_user_by_id(user_id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, 'Пользователь не найден')
    if is_self or await is_staff(current, auth):
        return UserRead.model_validate(target)
    return UserPublicRead(id=target.id)


# Штатный обработчик смены пароля из fastapi_fullauth, перепривязанный на наш путь.
_change_password = _library_route('/change-password')
router.add_api_route(
    '/me/change-password',
    _change_password.endpoint,
    methods=sorted(_change_password.methods or ()),
    response_model=_change_password.response_model,
    status_code=_change_password.status_code,
    description=_change_password.description,
    name='change_password',
)
