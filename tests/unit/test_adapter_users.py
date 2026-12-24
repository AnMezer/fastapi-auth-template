"""Прямые тесты SQLAlchemyAdapter: CRUD пользователей и роли."""

from uuid import uuid4

import pytest
from fastapi_fullauth.adapters import SQLAlchemyAdapter
from fastapi_fullauth.core.crypto import ahash_password, averify_password
from fastapi_fullauth.exceptions import UserAlreadyExistsError
from fastapi_fullauth.types import CreateUserSchema

from tests.data.tokens import build_refresh_token_record
from tests.data.users import (
    PRIMARY_USER,
    ROLE_ADMIN,
    ROLE_USER,
    SECOND_USER,
    UNKNOWN_EMAIL,
    UPPERCASE_EMAIL_USER,
)
from tests.factories import UserFactory


async def test_create_user_persists_hashed_password(
    adapter: SQLAlchemyAdapter, user_factory: UserFactory
) -> None:
    """Пароль хранится только в виде хеша, пользователь доступен по email."""
    user = await user_factory(PRIMARY_USER)

    stored = await adapter.get_user_by_email(PRIMARY_USER.email)
    assert stored is not None
    assert stored.id == user.id
    assert stored.email == PRIMARY_USER.email
    assert stored.is_active is True
    assert stored.is_verified is False
    assert stored.is_superuser is False

    hashed_password = await adapter.get_hashed_password(user.id)
    assert hashed_password is not None
    assert hashed_password != PRIMARY_USER.password
    assert await averify_password(PRIMARY_USER.password, hashed_password)


async def test_create_user_normalizes_email(
    adapter: SQLAlchemyAdapter, user_factory: UserFactory
) -> None:
    """Email приводится к нижнему регистру при создании и при поиске."""
    await user_factory(UPPERCASE_EMAIL_USER)

    stored = await adapter.get_user_by_email(UPPERCASE_EMAIL_USER.email.lower())

    assert stored is not None
    assert stored.email == UPPERCASE_EMAIL_USER.email.lower()


async def test_create_user_duplicate_email_raises(
    adapter: SQLAlchemyAdapter, user_factory: UserFactory
) -> None:
    """Дубликат email (в другом регистре) приводит к UserAlreadyExistsError."""
    await user_factory(PRIMARY_USER)

    with pytest.raises(UserAlreadyExistsError):
        await adapter.create_user(
            CreateUserSchema(
                email=PRIMARY_USER.email.upper(), password=PRIMARY_USER.password
            ),
            hashed_password='fake-hash',
        )


async def test_get_user_by_id_unknown_returns_none(
    adapter: SQLAlchemyAdapter,
) -> None:
    """Поиск несуществующего пользователя по id возвращает None."""
    assert await adapter.get_user_by_id(uuid4()) is None


async def test_get_user_by_email_unknown_returns_none(
    adapter: SQLAlchemyAdapter,
) -> None:
    """Поиск несуществующего email возвращает None."""
    assert await adapter.get_user_by_email(UNKNOWN_EMAIL) is None


async def test_update_user_changes_flags(
    adapter: SQLAlchemyAdapter, user_factory: UserFactory
) -> None:
    """update_user обновляет флаги и возвращает актуальную схему."""
    user = await user_factory(PRIMARY_USER)

    updated = await adapter.update_user(
        user.id, {'is_verified': True, 'is_superuser': True}
    )

    assert updated.is_verified is True
    assert updated.is_superuser is True

    stored = await adapter.get_user_by_email(PRIMARY_USER.email)
    assert stored is not None
    assert stored.is_verified is True
    assert stored.is_superuser is True


async def test_update_user_unknown_id_raises(adapter: SQLAlchemyAdapter) -> None:
    """Обновление несуществующего пользователя поднимает ValueError."""
    with pytest.raises(ValueError, match='not found'):
        await adapter.update_user(uuid4(), {'is_verified': True})


async def test_delete_user_removes_row(
    adapter: SQLAlchemyAdapter, user_factory: UserFactory
) -> None:
    """delete_user удаляет пользователя из БД."""
    user = await user_factory(PRIMARY_USER)

    await adapter.delete_user(user.id)

    assert await adapter.get_user_by_id(user.id) is None


async def test_delete_unknown_user_is_noop(adapter: SQLAlchemyAdapter) -> None:
    """Удаление несуществующего пользователя не бросает исключение."""
    await adapter.delete_user(uuid4())


async def test_delete_user_cascades_refresh_tokens(
    adapter: SQLAlchemyAdapter, user_factory: UserFactory
) -> None:
    """Удаление пользователя работает без загрузки токенов: их удаляет БД."""
    user = await user_factory(PRIMARY_USER)
    await adapter.store_refresh_token(
        build_refresh_token_record(user.id, 'digest-1')
    )

    await adapter.delete_user(user.id)

    assert await adapter.get_user_by_id(user.id) is None
    assert await adapter.get_refresh_token('digest-1') is None


async def test_set_password_replaces_hash(
    adapter: SQLAlchemyAdapter, user_factory: UserFactory
) -> None:
    """set_password заменяет хеш: старый пароль перестаёт подходить."""
    user = await user_factory(PRIMARY_USER)
    new_password = SECOND_USER.password

    await adapter.set_password(user.id, await ahash_password(new_password))

    hashed_password = await adapter.get_hashed_password(user.id)
    assert hashed_password is not None
    assert await averify_password(new_password, hashed_password)
    assert not await averify_password(PRIMARY_USER.password, hashed_password)


async def test_assign_role_attaches_role(
    adapter: SQLAlchemyAdapter, user_factory: UserFactory
) -> None:
    """assign_role создаёт роль и привязывает её к пользователю."""
    user = await user_factory(PRIMARY_USER)

    await adapter.assign_role(user.id, ROLE_ADMIN)

    assert await adapter.get_user_roles(user.id) == [ROLE_ADMIN]


async def test_assign_role_is_idempotent(
    adapter: SQLAlchemyAdapter, user_factory: UserFactory
) -> None:
    """Повторная выдача той же роли не создаёт дубликатов."""
    user = await user_factory(PRIMARY_USER)

    await adapter.assign_role(user.id, ROLE_ADMIN)
    await adapter.assign_role(user.id, ROLE_ADMIN)

    assert await adapter.get_user_roles(user.id) == [ROLE_ADMIN]


async def test_remove_role_detaches_only_target_role(
    adapter: SQLAlchemyAdapter, user_factory: UserFactory
) -> None:
    """remove_role снимает только указанную роль."""
    user = await user_factory(PRIMARY_USER)
    await adapter.assign_role(user.id, ROLE_ADMIN)
    await adapter.assign_role(user.id, ROLE_USER)

    await adapter.remove_role(user.id, ROLE_ADMIN)

    assert set(await adapter.get_user_roles(user.id)) == {ROLE_USER}
