from fastapi_fullauth.adapters import SQLAlchemyAdapter

from tests.data.tokens import (
    EXPIRED_TTL,
    FAMILY_ID,
    IP_ADDRESS,
    OTHER_FAMILY_ID,
    USER_AGENT,
    build_refresh_token_record,
)
from tests.data.users import PRIMARY_USER, SECOND_USER
from tests.factories import UserFactory


async def test_store_and_get_refresh_token(
    adapter: SQLAlchemyAdapter, user_factory: UserFactory
) -> None:
    """Сохранённый refresh-токен читается со всеми атрибутами."""
    user = await user_factory(PRIMARY_USER)
    record = build_refresh_token_record(user.id, 'digest-1')

    await adapter.store_refresh_token(record)

    stored = await adapter.get_refresh_token('digest-1')
    assert stored is not None
    assert stored.user_id == user.id
    assert stored.family_id == FAMILY_ID
    assert stored.revoked is False
    assert stored.user_agent == USER_AGENT
    assert stored.ip_address == IP_ADDRESS


async def test_get_unknown_refresh_token_returns_none(
    adapter: SQLAlchemyAdapter,
) -> None:
    """Неизвестный токен не находится."""
    assert await adapter.get_refresh_token('missing-digest') is None


async def test_revoke_refresh_token_is_one_shot(
    adapter: SQLAlchemyAdapter, user_factory: UserFactory
) -> None:
    """Первый отзыв возвращает True, повторный — False."""
    user = await user_factory(PRIMARY_USER)
    await adapter.store_refresh_token(build_refresh_token_record(user.id, 'digest-1'))

    assert await adapter.revoke_refresh_token('digest-1') is True
    assert await adapter.revoke_refresh_token('digest-1') is False

    stored = await adapter.get_refresh_token('digest-1')
    assert stored is not None
    assert stored.revoked is True


async def test_revoke_refresh_token_family_revokes_only_its_family(
    adapter: SQLAlchemyAdapter, user_factory: UserFactory
) -> None:
    """revoke_refresh_token_family отзывает токены только указанной семьи."""
    user = await user_factory(PRIMARY_USER)
    await adapter.store_refresh_token(build_refresh_token_record(user.id, 'digest-a'))
    await adapter.store_refresh_token(build_refresh_token_record(user.id, 'digest-b'))
    await adapter.store_refresh_token(
        build_refresh_token_record(user.id, 'digest-other', family_id=OTHER_FAMILY_ID)
    )

    await adapter.revoke_refresh_token_family(FAMILY_ID)

    first = await adapter.get_refresh_token('digest-a')
    second = await adapter.get_refresh_token('digest-b')
    other = await adapter.get_refresh_token('digest-other')
    assert first is not None and first.revoked is True
    assert second is not None and second.revoked is True
    assert other is not None and other.revoked is False


async def test_revoke_all_user_refresh_tokens(
    adapter: SQLAlchemyAdapter, user_factory: UserFactory
) -> None:
    """revoke_all_user_refresh_tokens не затрагивает чужого пользователя."""
    first_user = await user_factory(PRIMARY_USER)
    second_user = await user_factory(SECOND_USER)
    await adapter.store_refresh_token(
        build_refresh_token_record(first_user.id, 'first-digest-1')
    )
    await adapter.store_refresh_token(
        build_refresh_token_record(
            first_user.id, 'first-digest-2', family_id=OTHER_FAMILY_ID
        )
    )
    await adapter.store_refresh_token(
        build_refresh_token_record(second_user.id, 'second-digest')
    )

    await adapter.revoke_all_user_refresh_tokens(first_user.id)

    first = await adapter.get_refresh_token('first-digest-1')
    second = await adapter.get_refresh_token('first-digest-2')
    foreign = await adapter.get_refresh_token('second-digest')
    assert first is not None and first.revoked is True
    assert second is not None and second.revoked is True
    assert foreign is not None and foreign.revoked is False


async def test_prune_expired_refresh_tokens(
    adapter: SQLAlchemyAdapter, user_factory: UserFactory
) -> None:
    """prune_expired_refresh_tokens удаляет только просроченные токены."""
    user = await user_factory(PRIMARY_USER)
    await adapter.store_refresh_token(
        build_refresh_token_record(user.id, 'expired-digest', ttl=EXPIRED_TTL)
    )
    await adapter.store_refresh_token(
        build_refresh_token_record(user.id, 'live-digest')
    )

    removed = await adapter.prune_expired_refresh_tokens()

    assert removed == 1
    assert await adapter.get_refresh_token('expired-digest') is None
    assert await adapter.get_refresh_token('live-digest') is not None


async def test_list_user_sessions_returns_only_live_families(
    adapter: SQLAlchemyAdapter, user_factory: UserFactory
) -> None:
    """В список сессий попадают только живые (не отозванные и не истёкшие)."""
    user = await user_factory(PRIMARY_USER)
    await adapter.store_refresh_token(
        build_refresh_token_record(user.id, 'live-digest')
    )
    await adapter.store_refresh_token(
        build_refresh_token_record(
            user.id, 'revoked-digest', family_id=OTHER_FAMILY_ID, revoked=True
        )
    )
    await adapter.store_refresh_token(
        build_refresh_token_record(
            user.id,
            'expired-digest',
            family_id=OTHER_FAMILY_ID,
            ttl=EXPIRED_TTL,
        )
    )

    sessions = await adapter.list_user_sessions(user.id)

    assert len(sessions) == 1
    session = sessions[0]
    assert session.family_id == FAMILY_ID
    assert session.user_agent == USER_AGENT
    assert session.ip_address == IP_ADDRESS
    assert session.expires_at.tzinfo is not None
