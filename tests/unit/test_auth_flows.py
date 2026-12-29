"""Прямые тесты сценариев fastapi_fullauth (register/login/refresh)."""

import pytest
from fastapi_fullauth.core.crypto import averify_password, hash_refresh_token
from fastapi_fullauth.exceptions import (
    AuthenticationError,
    InvalidPasswordError,
    RefreshTokenReuseError,
    TokenError,
    UserAlreadyExistsError,
)
from fastapi_fullauth.flows.login import login
from fastapi_fullauth.flows.refresh import refresh
from fastapi_fullauth.flows.register import register
from fastapi_fullauth.fullauth import FullAuth
from fastapi_fullauth.types import CreateUserSchema, TokenPair, UserSchema

from tests.data.users import (
    PRIMARY_USER,
    UNKNOWN_EMAIL,
    WRONG_PASSWORD,
    UserData,
)


async def _register(fullauth: FullAuth, data: UserData) -> UserSchema:
    """Регистрирует пользователя тем же путём, что и роутер /auth/register."""
    return await register(
        fullauth.adapter,
        CreateUserSchema(email=data.email, password=data.password),
        login_field=fullauth.config.LOGIN_FIELD,
        hash_algorithm=fullauth.config.PASSWORD_HASH_ALGORITHM,
        password_validator=fullauth.password_validator,
    )


async def _login(fullauth: FullAuth, identifier: str, password: str) -> TokenPair:
    """Логинит пользователя тем же путём, что и роутер /auth/login."""
    return await login(
        adapter=fullauth.adapter,
        token_engine=fullauth.token_engine,
        identifier=identifier,
        password=password,
        login_field=fullauth.config.LOGIN_FIELD,
        lockout=fullauth.lockout,
        hash_algorithm=fullauth.config.PASSWORD_HASH_ALGORITHM,
        prevent_timing_attacks=fullauth.config.PREVENT_LOGIN_TIMING_ATTACKS,
    )


async def test_register_creates_user_with_hashed_password(
    fullauth: FullAuth,
) -> None:
    """Регистрация сохраняет пользователя и хеш пароля."""
    user = await _register(fullauth, PRIMARY_USER)

    assert user.email == PRIMARY_USER.email
    stored = await fullauth.adapter.get_user_by_email(PRIMARY_USER.email)
    assert stored is not None

    hashed_password = await fullauth.adapter.get_hashed_password(user.id)
    assert hashed_password is not None
    assert hashed_password != PRIMARY_USER.password
    assert await averify_password(PRIMARY_USER.password, hashed_password)


async def test_register_duplicate_email_raises(fullauth: FullAuth) -> None:
    """Повторная регистрация того же email невозможна."""
    await _register(fullauth, PRIMARY_USER)

    with pytest.raises(UserAlreadyExistsError):
        await _register(fullauth, PRIMARY_USER)


async def test_register_rejects_short_password(fullauth: FullAuth) -> None:
    """Пароль короче минимальной длины отклоняется валидатором."""
    with pytest.raises(InvalidPasswordError, match='at least 8 characters'):
        await register(
            fullauth.adapter,
            CreateUserSchema(email=PRIMARY_USER.email, password='short'),
            password_validator=fullauth.password_validator,
        )


async def test_login_returns_token_pair(fullauth: FullAuth) -> None:
    """Успешный логин возвращает пару токенов и сохраняет refresh-токен."""
    user = await _register(fullauth, PRIMARY_USER)

    tokens = await _login(fullauth, PRIMARY_USER.email, PRIMARY_USER.password)

    assert tokens.token_type == 'bearer'
    assert tokens.access_token
    assert tokens.refresh_token is not None
    assert tokens.expires_in == fullauth.config.ACCESS_TOKEN_EXPIRE_MINUTES * 60

    payload = await fullauth.token_engine.decode_token(
        tokens.access_token, expected_type='access'
    )
    assert payload.sub == str(user.id)
    assert payload.type == 'access'

    stored = await fullauth.adapter.get_refresh_token(
        hash_refresh_token(tokens.refresh_token)
    )
    assert stored is not None
    assert stored.user_id == user.id
    assert stored.revoked is False
    assert payload.family_id == stored.family_id


async def test_login_normalizes_email(fullauth: FullAuth) -> None:
    """Login находит пользователя по email в другом регистре."""
    await _register(fullauth, PRIMARY_USER)

    tokens = await _login(fullauth, PRIMARY_USER.email.upper(), PRIMARY_USER.password)

    assert tokens.access_token


async def test_login_wrong_password_raises(fullauth: FullAuth) -> None:
    """Неверный пароль даёт AuthenticationError."""
    await _register(fullauth, PRIMARY_USER)

    with pytest.raises(AuthenticationError):
        await _login(fullauth, PRIMARY_USER.email, WRONG_PASSWORD)


async def test_login_unknown_email_raises(fullauth: FullAuth) -> None:
    """Неизвестный email даёт AuthenticationError."""
    with pytest.raises(AuthenticationError):
        await _login(fullauth, UNKNOWN_EMAIL, PRIMARY_USER.password)


async def test_login_inactive_user_raises(fullauth: FullAuth) -> None:
    """Деактивированный пользователь не может залогиниться."""
    user = await _register(fullauth, PRIMARY_USER)
    await fullauth.adapter.update_user(user.id, {'is_active': False})

    with pytest.raises(AuthenticationError, match='deactivated'):
        await _login(fullauth, PRIMARY_USER.email, PRIMARY_USER.password)


async def test_refresh_rotates_tokens(fullauth: FullAuth) -> None:
    """Ротация выдаёт новую пару и отзывает старый refresh-токен."""
    user = await _register(fullauth, PRIMARY_USER)
    tokens = await _login(fullauth, PRIMARY_USER.email, PRIMARY_USER.password)
    assert tokens.refresh_token is not None

    rotated = await refresh(
        fullauth.adapter, fullauth.token_engine, tokens.refresh_token
    )

    assert rotated.refresh_token is not None
    assert rotated.refresh_token != tokens.refresh_token
    assert rotated.access_token != tokens.access_token

    old_record = await fullauth.adapter.get_refresh_token(
        hash_refresh_token(tokens.refresh_token)
    )
    new_record = await fullauth.adapter.get_refresh_token(
        hash_refresh_token(rotated.refresh_token)
    )
    assert old_record is not None
    assert new_record is not None
    assert old_record.revoked is True
    assert new_record.revoked is False
    assert new_record.family_id == old_record.family_id

    payload = await fullauth.token_engine.decode_token(
        rotated.access_token, expected_type='access'
    )
    assert payload.sub == str(user.id)
    assert payload.family_id == old_record.family_id


async def test_refresh_reuse_raises_and_revokes_family(fullauth: FullAuth) -> None:
    """Повторное использование старого refresh-токена отзывает всю семью."""
    await _register(fullauth, PRIMARY_USER)
    tokens = await _login(fullauth, PRIMARY_USER.email, PRIMARY_USER.password)
    assert tokens.refresh_token is not None

    rotated = await refresh(
        fullauth.adapter, fullauth.token_engine, tokens.refresh_token
    )
    assert rotated.refresh_token is not None

    with pytest.raises(RefreshTokenReuseError):
        await refresh(fullauth.adapter, fullauth.token_engine, tokens.refresh_token)

    new_record = await fullauth.adapter.get_refresh_token(
        hash_refresh_token(rotated.refresh_token)
    )
    assert new_record is not None
    assert new_record.revoked is True


async def test_refresh_with_invalid_token_raises(fullauth: FullAuth) -> None:
    """Некорректный refresh-токен отклоняется с TokenError."""
    with pytest.raises(TokenError):
        await refresh(fullauth.adapter, fullauth.token_engine, 'not-a-valid-token')
