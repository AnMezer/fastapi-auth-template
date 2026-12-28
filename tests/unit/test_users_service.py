from uuid import uuid4

import pytest
from fastapi_fullauth.adapters import SQLAlchemyAdapter
from fastapi_fullauth.core.crypto import averify_password
from fastapi_fullauth.exceptions import (
    InvalidPasswordError,
    UserAlreadyExistsError,
)
from pydantic import ValidationError

from src.core.logging import configure_logging
from src.exceptions.users import UserNotFoundError
from src.services.users import assign_role, create_user, set_superuser
from tests.data.users import PRIMARY_USER, ROLE_ADMIN, ROLE_USER
from tests.factories import UserFactory


async def test_create_user_creates_user_with_hashed_password(
    adapter: SQLAlchemyAdapter, capsys: pytest.CaptureFixture[str]
) -> None:
    """create_user создаёт пользователя, хеширует пароль и пишет user.created."""
    configure_logging(level='INFO', output='console')

    created = await create_user(PRIMARY_USER.email, PRIMARY_USER.password)

    assert created.email == PRIMARY_USER.email
    assert created.is_active is True
    assert created.is_superuser is False
    stored = await adapter.get_user_by_email(PRIMARY_USER.email)
    assert stored is not None
    assert stored.id == created.id
    hashed_password = await adapter.get_hashed_password(created.id)
    assert hashed_password is not None
    assert hashed_password != PRIMARY_USER.password
    assert await averify_password(PRIMARY_USER.password, hashed_password) is True
    assert 'user.created' in capsys.readouterr().out


async def test_create_user_duplicate_email_raises(
    adapter: SQLAlchemyAdapter,
    user_factory: UserFactory,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """create_user на занятый email поднимает ошибку и пишет событие user.exists."""
    await user_factory(PRIMARY_USER)
    configure_logging(level='INFO', output='console')

    with pytest.raises(UserAlreadyExistsError):
        await create_user(PRIMARY_USER.email, PRIMARY_USER.password)

    assert 'user.exists' in capsys.readouterr().out


async def test_create_user_validates_input(adapter: SQLAlchemyAdapter) -> None:
    """Некорректный email или короткий пароль отклоняются до создания пользователя."""
    with pytest.raises(ValidationError):
        await create_user('not-an-email', PRIMARY_USER.password)
    with pytest.raises(InvalidPasswordError):
        await create_user(PRIMARY_USER.email, 'short')

    assert await adapter.get_user_by_email(PRIMARY_USER.email) is None


async def test_assign_role_grants_admin_and_user(
    adapter: SQLAlchemyAdapter,
    user_factory: UserFactory,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """assign_role выдаёт роли admin и user по id и пишет user.role_assigned."""
    user = await user_factory(PRIMARY_USER)
    configure_logging(level='INFO', output='console')

    assigned = await assign_role(user.id, ROLE_ADMIN)

    assert assigned.id == user.id
    assert await adapter.get_user_roles(user.id) == [ROLE_ADMIN]
    assert 'user.role_assigned' in capsys.readouterr().out

    await assign_role(user.id, ROLE_USER)
    assert set(await adapter.get_user_roles(user.id)) == {ROLE_ADMIN, ROLE_USER}


async def test_assign_role_accepts_string_id(
    adapter: SQLAlchemyAdapter, user_factory: UserFactory
) -> None:
    """assign_role принимает id строкой (удобно для консоли)."""
    user = await user_factory(PRIMARY_USER)

    await assign_role(str(user.id), ROLE_ADMIN)

    assert await adapter.get_user_roles(user.id) == [ROLE_ADMIN]


async def test_assign_role_rejects_unknown_role(
    adapter: SQLAlchemyAdapter, user_factory: UserFactory
) -> None:
    """assign_role отклоняет роль вне admin/user и не меняет роли пользователя."""
    user = await user_factory(PRIMARY_USER)

    with pytest.raises(ValueError, match='Неизвестная роль'):
        await assign_role(user.id, 'root')

    assert await adapter.get_user_roles(user.id) == []


async def test_assign_role_rejects_malformed_id(
    adapter: SQLAlchemyAdapter,
) -> None:
    """assign_role на невалидную строку id поднимает ValueError."""
    with pytest.raises(ValueError, match='Некорректный id'):
        await assign_role('not-a-uuid', ROLE_ADMIN)


async def test_assign_role_unknown_id_raises(adapter: SQLAlchemyAdapter) -> None:
    """assign_role для несуществующего id поднимает UserNotFoundError."""
    with pytest.raises(UserNotFoundError):
        await assign_role(uuid4(), ROLE_ADMIN)


async def test_set_superuser_toggles_flag(
    adapter: SQLAlchemyAdapter,
    user_factory: UserFactory,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """set_superuser включает и выключает флаг is_superuser по id, пишет событие."""
    user = await user_factory(PRIMARY_USER)
    configure_logging(level='INFO', output='console')

    enabled = await set_superuser(str(user.id))

    assert enabled.id == user.id
    assert enabled.is_superuser is True
    stored = await adapter.get_user_by_id(user.id)
    assert stored is not None
    assert stored.is_superuser is True
    assert 'user.superuser_updated' in capsys.readouterr().out

    disabled = await set_superuser(user.id, enabled=False)
    assert disabled.is_superuser is False


async def test_set_superuser_unknown_id_raises(adapter: SQLAlchemyAdapter) -> None:
    """set_superuser для несуществующего id поднимает UserNotFoundError."""
    with pytest.raises(UserNotFoundError):
        await set_superuser(uuid4())
