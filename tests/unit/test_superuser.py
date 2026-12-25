"""Прямые тесты утилиты create_superuser."""

import pytest
from fastapi_fullauth.adapters import SQLAlchemyAdapter
from fastapi_fullauth.core.crypto import averify_password
from fastapi_fullauth.exceptions import UserAlreadyExistsError
from fastapi_fullauth.utils import create_superuser

from tests.data.users import SUPERUSER


async def test_create_superuser_sets_flags_and_password(
    adapter: SQLAlchemyAdapter,
) -> None:
    """Суперпользователь создаётся подтверждённым и с захешированным паролем."""
    user = await create_superuser(
        adapter=adapter,
        email=SUPERUSER.email,
        password=SUPERUSER.password,
    )

    assert user.email == SUPERUSER.email
    assert user.is_superuser is True
    assert user.is_verified is True

    hashed_password = await adapter.get_hashed_password(user.id)
    assert hashed_password is not None
    assert hashed_password != SUPERUSER.password
    assert await averify_password(SUPERUSER.password, hashed_password)


async def test_create_superuser_duplicate_raises(
    adapter: SQLAlchemyAdapter,
) -> None:
    """Повторное создание суперпользователя с тем же email падает."""
    await create_superuser(
        adapter=adapter,
        email=SUPERUSER.email,
        password=SUPERUSER.password,
    )

    with pytest.raises(UserAlreadyExistsError):
        await create_superuser(
            adapter=adapter,
            email=SUPERUSER.email,
            password=SUPERUSER.password,
        )
