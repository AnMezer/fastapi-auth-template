import pytest
from fastapi_fullauth.fullauth import FullAuth
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.models.user import User
from src.services import auth as auth_service
from tests.api.users_helpers import (
    AUTH_PREFIX,
    USERS_PREFIX,
    auth_headers,
    login_tokens,
)
from tests.data.users import PRIMARY_USER
from tests.factories import UserFactory

COMPLEXITY_FIELDS = (
    'password_require_uppercase',
    'password_require_lowercase',
    'password_require_digit',
    'password_require_special',
)


@pytest.fixture
def complex_password_policy(
    fullauth: FullAuth, monkeypatch: pytest.MonkeyPatch
) -> FullAuth:
    """Включает все требования к сложности пароля на текущем fullauth."""
    for field in COMPLEXITY_FIELDS:
        monkeypatch.setattr(settings, field, True)
    monkeypatch.setattr(
        fullauth,
        'password_validator',
        auth_service._password_validator(auth_service._auth_config()),
    )
    return fullauth


@pytest.mark.parametrize(
    ('password', 'expected_error'),
    (
        ('weakpassword1!', 'uppercase'),
        ('WEAKPASSWORD1!', 'lowercase'),
        ('WeakPassword!', 'digit'),
        ('StrongPass123', 'special'),
    ),
    ids=('no-uppercase', 'no-lowercase', 'no-digit', 'no-special'),
)
async def test_register_enforces_password_complexity(
    client: AsyncClient,
    complex_password_policy: FullAuth,
    db_session: AsyncSession,
    password: str,
    expected_error: str,
) -> None:
    """Регистрация отклоняет пароль без нужного по настройкам символа."""
    response = await client.post(
        f'{AUTH_PREFIX}/register',
        json={'email': 'policy@example.com', 'password': password},
    )

    assert response.status_code == 422
    assert expected_error in response.text
    users_count = await db_session.scalar(select(func.count()).select_from(User))
    assert users_count == 0


async def test_register_accepts_complex_password(
    client: AsyncClient, complex_password_policy: FullAuth
) -> None:
    """Пароль, удовлетворяющий всем требованиям, проходит регистрацию."""
    response = await client.post(
        f'{AUTH_PREFIX}/register',
        json={'email': 'policy@example.com', 'password': 'StrongPass123!'},
    )

    assert response.status_code == 202


async def test_change_password_enforces_password_complexity(
    client: AsyncClient,
    complex_password_policy: FullAuth,
    user_factory: UserFactory,
) -> None:
    """Смена пароля проверяет новый пароль по тем же правилам сложности."""
    await user_factory(PRIMARY_USER)
    tokens = await login_tokens(client, PRIMARY_USER)

    response = await client.post(
        f'{USERS_PREFIX}/me/change-password',
        json={
            'current_password': PRIMARY_USER.password,
            'new_password': 'NewStrongPass123',
        },
        headers=auth_headers(tokens['access_token']),
    )

    assert response.status_code == 422
    assert 'special' in response.text
