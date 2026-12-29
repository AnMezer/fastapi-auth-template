from uuid import UUID, uuid4

import pytest
from fastapi_fullauth.adapters import SQLAlchemyAdapter
from fastapi_fullauth.fullauth import FullAuth
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.models.user import User, UserRole
from tests.api.users_helpers import (
    AUTH_PREFIX,
    INVALID_USER_UPDATE_PAYLOADS,
    JSON_HEADERS,
    RAW_INVALID_USER_UPDATE_BODIES,
    USERS_PREFIX,
    auth_headers,
    login_tokens,
    token_for,
)
from tests.data.users import PRIMARY_USER, ROLE_ADMIN, SECOND_USER
from tests.factories import UserFactory


async def _stored_user(
    session_maker: async_sessionmaker[AsyncSession], user_id: UUID
) -> User | None:
    """Читает пользователя из свежей сессии для проверки сохранения в БД."""
    async with session_maker() as session:
        return await session.scalar(select(User).where(User.id == user_id))


async def test_update_user_requires_token(client: AsyncClient) -> None:
    """PATCH /users/{id} без токена отдаёт 401."""
    response = await client.patch(
        f'{USERS_PREFIX}/{uuid4()}', json={'is_active': False}
    )

    assert response.status_code == 401


async def test_update_user_forbidden_for_plain_user(
    client: AsyncClient, fullauth: FullAuth, user_factory: UserFactory
) -> None:
    """PATCH /users/{id} обычному пользователю: 403."""
    user = await user_factory(PRIMARY_USER)
    other = await user_factory(SECOND_USER)

    response = await client.patch(
        f'{USERS_PREFIX}/{other.id}',
        json={'is_active': False},
        headers=auth_headers(token_for(fullauth, user.id)),
    )

    assert response.status_code == 403


async def test_update_user_forbidden_for_admin(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """PATCH /users/{id} админу (без флага суперпользователя) тоже 403."""
    admin = await user_factory(PRIMARY_USER)
    other = await user_factory(SECOND_USER)
    await adapter.assign_role(admin.id, ROLE_ADMIN)

    response = await client.patch(
        f'{USERS_PREFIX}/{other.id}',
        json={'is_active': False},
        headers=auth_headers(token_for(fullauth, admin.id)),
    )

    assert response.status_code == 403


async def test_update_user_changes_fields(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
    session_maker: async_sessionmaker[AsyncSession],
) -> None:
    """Суперпользователь меняет email и флаги пользователя."""
    admin = await user_factory(PRIMARY_USER)
    other = await user_factory(SECOND_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})

    response = await client.patch(
        f'{USERS_PREFIX}/{other.id}',
        json={'email': 'updated@example.com', 'is_active': False, 'is_verified': True},
        headers=auth_headers(token_for(fullauth, admin.id)),
    )

    assert response.status_code == 200
    assert response.json() == {
        'id': str(other.id),
        'email': 'updated@example.com',
        'is_active': False,
        'is_verified': True,
        'is_superuser': False,
    }
    stored = await _stored_user(session_maker, other.id)
    assert stored is not None
    assert stored.email == 'updated@example.com'
    assert stored.is_active is False
    assert stored.is_verified is True


async def test_deactivation_revokes_existing_tokens(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """Деактивация ломает уже выданные токены пользователя (401 на access и refresh)."""
    admin = await user_factory(PRIMARY_USER)
    victim = await user_factory(SECOND_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})
    tokens = await login_tokens(client, SECOND_USER)
    me_before = await client.get(
        f'{USERS_PREFIX}/me', headers=auth_headers(tokens['access_token'])
    )
    assert me_before.status_code == 200

    response = await client.patch(
        f'{USERS_PREFIX}/{victim.id}',
        json={'is_active': False},
        headers=auth_headers(token_for(fullauth, admin.id)),
    )

    assert response.status_code == 200
    assert response.json()['is_active'] is False
    me_after = await client.get(
        f'{USERS_PREFIX}/me', headers=auth_headers(tokens['access_token'])
    )
    refresh = await client.post(
        f'{AUTH_PREFIX}/refresh', json={'refresh_token': tokens['refresh_token']}
    )
    assert me_after.status_code == 401
    assert refresh.status_code == 401


async def test_update_user_unknown_id_returns_404(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """PATCH несуществующего пользователя: 404."""
    admin = await user_factory(PRIMARY_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})

    response = await client.patch(
        f'{USERS_PREFIX}/{uuid4()}',
        json={'is_active': False},
        headers=auth_headers(token_for(fullauth, admin.id)),
    )

    assert response.status_code == 404
    assert response.json() == {'detail': 'Пользователь не найден'}


@pytest.mark.parametrize(
    'payload',
    (
        {'is_active': False},
        {'email': 'self.updated@example.com', 'is_active': False},
    ),
    ids=('only-is-active', 'with-email'),
)
async def test_update_user_cannot_deactivate_self(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
    session_maker: async_sessionmaker[AsyncSession],
    payload: dict[str, object],
) -> None:
    """Суперпользователь не может снять is_active с собственного аккаунта."""
    admin = await user_factory(PRIMARY_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})
    before = await _stored_user(session_maker, admin.id)
    assert before is not None

    response = await client.patch(
        f'{USERS_PREFIX}/{admin.id}',
        json=payload,
        headers=auth_headers(token_for(fullauth, admin.id)),
    )

    assert response.status_code == 400
    assert response.json() == {'detail': 'Нельзя деактивировать собственный аккаунт'}
    after = await _stored_user(session_maker, admin.id)
    assert after is not None
    assert (after.email, after.is_active, after.is_verified) == (
        before.email,
        before.is_active,
        before.is_verified,
    )


async def test_update_user_duplicate_email_returns_409(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
    session_maker: async_sessionmaker[AsyncSession],
) -> None:
    """Занятый email при PATCH: 409 от обработчика IntegrityError."""
    admin = await user_factory(PRIMARY_USER)
    other = await user_factory(SECOND_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})
    before = await _stored_user(session_maker, other.id)
    assert before is not None

    response = await client.patch(
        f'{USERS_PREFIX}/{other.id}',
        json={'email': PRIMARY_USER.email},
        headers=auth_headers(token_for(fullauth, admin.id)),
    )

    assert response.status_code == 409
    assert response.json() == {'detail': 'Конфликт данных'}
    after = await _stored_user(session_maker, other.id)
    assert after is not None
    assert after.email == before.email


@pytest.mark.parametrize('payload', INVALID_USER_UPDATE_PAYLOADS, ids=repr)
async def test_update_user_rejects_invalid_payload(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
    session_maker: async_sessionmaker[AsyncSession],
    payload: dict[str, object],
) -> None:
    """null, пустые строки, нестроковые типы и лишние поля дают 422, а не 500."""
    admin = await user_factory(PRIMARY_USER)
    other = await user_factory(SECOND_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})
    before = await _stored_user(session_maker, other.id)
    assert before is not None

    response = await client.patch(
        f'{USERS_PREFIX}/{other.id}',
        json=payload,
        headers=auth_headers(token_for(fullauth, admin.id)),
    )

    assert response.status_code == 422
    assert isinstance(response.json()['detail'], list)
    after = await _stored_user(session_maker, other.id)
    assert after is not None
    assert (after.email, after.is_active, after.is_verified) == (
        before.email,
        before.is_active,
        before.is_verified,
    )


@pytest.mark.parametrize('body', RAW_INVALID_USER_UPDATE_BODIES, ids=repr)
async def test_update_user_rejects_raw_invalid_body(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
    body: str,
) -> None:
    """Битый JSON, NaN/Infinity и не-объект дают 422, а не 500."""
    admin = await user_factory(PRIMARY_USER)
    other = await user_factory(SECOND_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})
    headers = {**JSON_HEADERS, **auth_headers(token_for(fullauth, admin.id))}

    response = await client.patch(
        f'{USERS_PREFIX}/{other.id}', content=body, headers=headers
    )

    assert response.status_code == 422
    assert isinstance(response.json()['detail'], list)


async def test_update_user_rejects_non_json_content_type(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """JSON-тело с Content-Type text/plain не принимается (422)."""
    admin = await user_factory(PRIMARY_USER)
    other = await user_factory(SECOND_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})
    headers = {
        **auth_headers(token_for(fullauth, admin.id)),
        'Content-Type': 'text/plain',
    }

    response = await client.patch(
        f'{USERS_PREFIX}/{other.id}',
        content='{"is_active": false}',
        headers=headers,
    )

    assert response.status_code == 422


async def test_delete_user_requires_token(client: AsyncClient) -> None:
    """DELETE /users/{id} без токена отдаёт 401."""
    response = await client.delete(f'{USERS_PREFIX}/{uuid4()}')

    assert response.status_code == 401


async def test_delete_user_forbidden_for_plain_user(
    client: AsyncClient, fullauth: FullAuth, user_factory: UserFactory
) -> None:
    """DELETE /users/{id} обычному пользователю: 403."""
    user = await user_factory(PRIMARY_USER)
    other = await user_factory(SECOND_USER)

    response = await client.delete(
        f'{USERS_PREFIX}/{other.id}',
        headers=auth_headers(token_for(fullauth, user.id)),
    )

    assert response.status_code == 403
    assert response.json() == {'detail': 'Not enough permissions'}


async def test_delete_user_forbidden_for_admin(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """DELETE /users/{id} админу (без флага суперпользователя) тоже 403."""
    admin = await user_factory(PRIMARY_USER)
    other = await user_factory(SECOND_USER)
    await adapter.assign_role(admin.id, ROLE_ADMIN)

    response = await client.delete(
        f'{USERS_PREFIX}/{other.id}',
        headers=auth_headers(token_for(fullauth, admin.id)),
    )

    assert response.status_code == 403


async def test_delete_user_removes_account_and_token(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
    db_session: AsyncSession,
) -> None:
    """Суперпользователь удаляет другого: 204, профиль 404, токен 401, роли удалены."""
    admin = await user_factory(PRIMARY_USER)
    victim = await user_factory(SECOND_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})
    await adapter.assign_role(victim.id, ROLE_ADMIN)
    victim_roles_query = (
        select(func.count()).select_from(UserRole).where(UserRole.user_id == victim.id)
    )

    assigned = await db_session.scalar(victim_roles_query)
    response = await client.delete(
        f'{USERS_PREFIX}/{victim.id}',
        headers=auth_headers(token_for(fullauth, admin.id)),
    )
    remaining = await db_session.scalar(victim_roles_query)

    assert assigned == 1
    assert response.status_code == 204
    assert response.content == b''
    assert remaining == 0

    deleted = await client.get(
        f'{USERS_PREFIX}/{victim.id}',
        headers=auth_headers(token_for(fullauth, admin.id)),
    )
    victim_me = await client.get(
        f'{USERS_PREFIX}/me',
        headers=auth_headers(token_for(fullauth, victim.id)),
    )
    assert deleted.status_code == 404
    assert victim_me.status_code == 401


async def test_delete_user_rejects_refresh_token(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """Refresh-токен удалённого пользователя больше не принимается."""
    admin = await user_factory(PRIMARY_USER)
    victim = await user_factory(SECOND_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})
    tokens = await login_tokens(client, SECOND_USER)

    response = await client.delete(
        f'{USERS_PREFIX}/{victim.id}',
        headers=auth_headers(token_for(fullauth, admin.id)),
    )
    refreshed = await client.post(
        f'{AUTH_PREFIX}/refresh', json={'refresh_token': tokens['refresh_token']}
    )

    assert response.status_code == 204
    assert refreshed.status_code == 401


async def test_delete_user_unknown_id_returns_404(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """DELETE несуществующего пользователя: 404."""
    admin = await user_factory(PRIMARY_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})

    response = await client.delete(
        f'{USERS_PREFIX}/{uuid4()}',
        headers=auth_headers(token_for(fullauth, admin.id)),
    )

    assert response.status_code == 404
    assert response.json() == {'detail': 'Пользователь не найден'}


async def test_delete_user_self_returns_400(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
) -> None:
    """Суперпользователь не может удалить собственный аккаунт (400)."""
    admin = await user_factory(PRIMARY_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})

    response = await client.delete(
        f'{USERS_PREFIX}/{admin.id}',
        headers=auth_headers(token_for(fullauth, admin.id)),
    )

    assert response.status_code == 400
    assert response.json() == {'detail': 'Нельзя удалить собственный аккаунт'}


@pytest.mark.parametrize('method', ('PATCH', 'DELETE'))
@pytest.mark.parametrize('raw_id', ('not-a-uuid', '123', 'null'), ids=repr)
async def test_users_update_delete_reject_non_uuid_id(
    client: AsyncClient,
    adapter: SQLAlchemyAdapter,
    fullauth: FullAuth,
    user_factory: UserFactory,
    method: str,
    raw_id: str,
) -> None:
    """Невалидный user_id в PATCH/DELETE отклоняется валидацией (422)."""
    admin = await user_factory(PRIMARY_USER)
    await adapter.update_user(admin.id, {'is_superuser': True})

    response = await client.request(
        method,
        f'{USERS_PREFIX}/{raw_id}',
        headers=auth_headers(token_for(fullauth, admin.id)),
    )

    assert response.status_code == 422
    assert isinstance(response.json()['detail'], list)
