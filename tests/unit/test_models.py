"""Прямые тесты ORM-моделей пользователей."""

import pytest
from sqlalchemy import select
from sqlalchemy.exc import InvalidRequestError
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.user import Role, User, UserRole
from tests.data.users import PRIMARY_USER, ROLE_ADMIN


async def test_user_defaults(db_session: AsyncSession) -> None:
    """Новый пользователь получает id, created_at и дефолтные флаги."""
    user = User(email=PRIMARY_USER.email)
    db_session.add(user)
    await db_session.commit()

    assert user.id is not None
    assert user.created_at is not None
    assert user.created_at.tzinfo is not None
    assert user.is_active is True
    assert user.is_verified is False
    assert user.is_superuser is False
    assert user.hashed_password is None


async def test_user_roles_relationship(db_session: AsyncSession) -> None:
    """Роли подключаются к пользователю через fullauth_user_roles."""
    user = User(email=PRIMARY_USER.email)
    role = Role(name=ROLE_ADMIN)
    db_session.add_all([user, role])
    await db_session.flush()
    db_session.add(UserRole(user_id=user.id, role_id=role.id))
    await db_session.commit()

    fetched = await db_session.scalar(
        select(User).where(User.email == PRIMARY_USER.email)
    )

    assert fetched is not None
    assert [item.name for item in fetched.roles] == [ROLE_ADMIN]


async def test_user_refresh_tokens_raise_on_lazy_load(
    db_session: AsyncSession,
) -> None:
    """Связь refresh_tokens объявлена с lazy='raise': обращение падает."""
    user = User(email=PRIMARY_USER.email)
    db_session.add(user)
    await db_session.commit()

    fetched = await db_session.scalar(
        select(User).where(User.email == PRIMARY_USER.email)
    )

    assert fetched is not None
    with pytest.raises(InvalidRequestError, match="lazy='raise'"):
        _ = fetched.refresh_tokens
