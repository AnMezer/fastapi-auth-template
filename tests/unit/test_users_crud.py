from uuid import uuid4

import pytest
from fastapi_fullauth.adapters import SQLAlchemyAdapter
from sqlalchemy.ext.asyncio import AsyncSession

from src.exceptions.users import UserNotFoundError
from src.services.auth import users_crud
from tests.data.users import PRIMARY_USER, ROLE_ADMIN, SECOND_USER, SUPERUSER
from tests.factories import UserFactory


async def test_get_returns_user_or_none(
    adapter: SQLAlchemyAdapter, user_factory: UserFactory
) -> None:
    """get возвращает пользователя по id и None для несуществующего."""
    user = await user_factory(PRIMARY_USER)

    found = await users_crud.get(user.id)
    missing = await users_crud.get(uuid4())

    assert found is not None
    assert found.id == user.id
    assert found.email == PRIMARY_USER.email
    assert missing is None


async def test_get_roles_returns_assigned_roles(
    adapter: SQLAlchemyAdapter, user_factory: UserFactory
) -> None:
    """get_roles отдаёт пустой список без ролей и назначенные роли после assign."""
    user = await user_factory(PRIMARY_USER)

    assert await users_crud.get_roles(user.id) == []
    await adapter.assign_role(user.id, ROLE_ADMIN)
    assert await users_crud.get_roles(user.id) == [ROLE_ADMIN]


async def test_update_changes_fields(
    adapter: SQLAlchemyAdapter, user_factory: UserFactory
) -> None:
    """update меняет переданные поля и возвращает обновлённого пользователя."""
    user = await user_factory(PRIMARY_USER)

    updated = await users_crud.update(
        user.id, {'email': 'updated@example.com', 'is_active': False}
    )

    assert updated.email == 'updated@example.com'
    assert updated.is_active is False
    stored = await users_crud.get(user.id)
    assert stored is not None
    assert stored.email == 'updated@example.com'


async def test_update_missing_user_raises_not_found(adapter: SQLAlchemyAdapter) -> None:
    """Обновление исчезнувшего пользователя переводит ошибку адаптера в 404."""
    with pytest.raises(UserNotFoundError):
        await users_crud.update(uuid4(), {'is_active': False})


async def test_delete_removes_user(
    adapter: SQLAlchemyAdapter, user_factory: UserFactory
) -> None:
    """delete удаляет пользователя: get после этого возвращает None."""
    user = await user_factory(PRIMARY_USER)

    await users_crud.delete(user.id)

    assert await users_crud.get(user.id) is None


async def test_get_all_paginates(
    adapter: SQLAlchemyAdapter,
    db_session: AsyncSession,
    user_factory: UserFactory,
) -> None:
    """get_all отдаёт страницы limit/offset без пересечений и пропусков."""
    for data in (PRIMARY_USER, SECOND_USER, SUPERUSER):
        await user_factory(data)

    everything = await users_crud.get_all(db_session, limit=10, offset=0)
    first_page = await users_crud.get_all(db_session, limit=2, offset=0)
    second_page = await users_crud.get_all(db_session, limit=2, offset=2)

    assert len(everything) == 3
    assert len(first_page) == 2
    assert len(second_page) == 1
    assert [u.email for u in first_page + second_page] == [u.email for u in everything]
