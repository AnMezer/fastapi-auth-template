from unittest.mock import AsyncMock

import pytest
from fastapi_fullauth.adapters import SQLAlchemyAdapter

from src.core.config import settings
from src.core.logging import configure_logging
from src.services import system as system_service
from src.services.system import ensure_superuser
from tests.data.users import SUPERUSER


async def test_ensure_superuser_creates_user(
    adapter: SQLAlchemyAdapter, capsys: pytest.CaptureFixture[str]
) -> None:
    """ensure_superuser создаёт суперпользователя и пишет событие superuser.created."""
    configure_logging(level='INFO', output='console')

    created = await ensure_superuser(
        adapter, email=SUPERUSER.email, password=SUPERUSER.password
    )

    assert created is True
    stored = await adapter.get_user_by_email(SUPERUSER.email)
    assert stored is not None
    assert stored.is_superuser is True
    assert 'superuser.created' in capsys.readouterr().out


async def test_ensure_superuser_keeps_existing(
    adapter: SQLAlchemyAdapter, capsys: pytest.CaptureFixture[str]
) -> None:
    """Повторный вызов не падает и пишет событие superuser.exists."""
    await ensure_superuser(adapter, email=SUPERUSER.email, password=SUPERUSER.password)
    configure_logging(level='INFO', output='console')

    created = await ensure_superuser(
        adapter, email=SUPERUSER.email, password=SUPERUSER.password
    )

    assert created is False
    assert 'superuser.exists' in capsys.readouterr().out


async def test_ensure_superuser_logs_failure(
    adapter: SQLAlchemyAdapter,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Ошибка создания не роняет старт: False и событие superuser.create_failed."""
    monkeypatch.setattr(
        system_service, 'create_superuser', AsyncMock(side_effect=RuntimeError('boom'))
    )
    configure_logging(level='INFO', output='console')

    created = await ensure_superuser(
        adapter, email=SUPERUSER.email, password=SUPERUSER.password
    )

    output = capsys.readouterr().out
    assert created is False
    assert 'superuser.create_failed' in output
    assert 'Traceback (most recent call last)' in output


async def test_ensure_superuser_ignores_password_complexity(
    adapter: SQLAlchemyAdapter, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Пароль суперпользователя при старте не проверяется политикой сложности."""
    for field in (
        'password_require_uppercase',
        'password_require_lowercase',
        'password_require_digit',
        'password_require_special',
    ):
        monkeypatch.setattr(settings, field, True)

    created = await ensure_superuser(adapter, email=SUPERUSER.email, password='short')

    assert created is True
    stored = await adapter.get_user_by_email(SUPERUSER.email)
    assert stored is not None
    assert stored.is_superuser is True
