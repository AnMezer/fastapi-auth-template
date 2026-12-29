import logging
import re
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pytest

from src.core import logging as core_logging
from src.core.config import settings
from src.core.logging import (
    LogFormatter,
    configure_logging,
    get_logger,
    log_context,
)


def _parse_line(line: str) -> dict[str, str]:
    """Разбирает строку лога на колонки."""
    columns = [column.strip() for column in line.strip().split(' | ')]
    return {
        'timestamp': columns[0],
        'level': columns[1],
        'source': columns[2],
        'event': columns[3],
        'fields': ' '.join(columns[4:-1]),
        'message': columns[-1],
    }


def test_console_line_has_expected_columns(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Консольная строка: время, уровень, источник, событие, сообщение."""
    configure_logging(level='INFO', output='console')
    get_logger('tests.app').info('Something happened', extra={'event': 'auth.login'})

    parsed = _parse_line(capsys.readouterr().out)

    assert parsed['level'] == 'INFO'
    assert parsed['source'] == 'system'
    assert parsed['event'] == 'auth.login'
    assert parsed['message'] == 'Something happened'
    assert parsed['fields'] == ''
    datetime.fromisoformat(parsed['timestamp'])


def test_event_defaults_to_logger_name(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Если event не передан, в колонке события — имя логгера."""
    configure_logging(level='INFO', output='console')
    get_logger('tests.defaults').warning('No event provided')

    parsed = _parse_line(capsys.readouterr().out)

    assert parsed['event'] == 'tests.defaults'
    assert parsed['level'] == 'WARNING'


def test_user_context_sets_source_user_id_and_roles(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """log_context(user_id, user_roles) даёт source=user и поля в записи."""
    configure_logging(level='INFO', output='console')
    logger = get_logger('tests.context')

    with log_context(user_id='3f2a', user_roles=['admin', 'user']):
        logger.info('User logged in', extra={'event': 'auth.login'})

    line = capsys.readouterr().out.strip()
    parsed = _parse_line(line)

    # Колонок ровно шесть: время, уровень, источник, событие, поля, сообщение.
    assert line.count(' | ') == 5
    assert parsed['source'] == 'user'
    assert parsed['fields'] == 'user_id=3f2a user_roles=admin,user'


def test_context_is_reset_after_block(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """После выхода из log_context поля и источник возвращаются к system."""
    configure_logging(level='INFO', output='console')
    logger = get_logger('tests.reset')

    with log_context(user_id='3f2a'):
        logger.info('Inside', extra={'event': 'demo.inside'})
    logger.info('Outside', extra={'event': 'demo.outside'})

    lines = capsys.readouterr().out.strip().splitlines()
    inside = _parse_line(lines[0])
    outside = _parse_line(lines[-1])

    assert inside['source'] == 'user'
    assert outside['source'] == 'system'
    assert outside['fields'] == ''


@pytest.mark.parametrize('user_id', (None, ''), ids=repr)
def test_none_and_empty_user_id_keep_system_source(
    capsys: pytest.CaptureFixture[str], user_id: str | None
) -> None:
    """user_id=None или пустая строка — пользователь неизвестен, source=system."""
    configure_logging(level='INFO', output='console')
    logger = get_logger('tests.empty')

    with log_context(user_id=user_id):
        logger.info('No user', extra={'event': 'demo.no_user'})

    parsed = _parse_line(capsys.readouterr().out)

    assert parsed['source'] == 'system'


def test_extra_fields_are_rendered(capsys: pytest.CaptureFixture[str]) -> None:
    """Поля из extra попадают в колонку полей как key=value."""
    configure_logging(level='INFO', output='console')
    get_logger('tests.extra').info(
        'Login failed',
        extra={'event': 'auth.login_failed', 'attempt': 3, 'user_id': '3f2a'},
    )

    line = capsys.readouterr().out.strip()
    parsed = _parse_line(line)

    assert line.count(' | ') == 5
    assert parsed['source'] == 'user'
    assert parsed['fields'] == 'attempt=3 user_id=3f2a'


def test_exception_traceback_is_readable(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """logger.exception добавляет трейсбэк следующими строками после записи."""
    configure_logging(level='INFO', output='console')
    logger = get_logger('tests.errors')

    try:
        raise ValueError('boom')
    except ValueError:
        logger.exception('Failed to handle', extra={'event': 'auth.failed'})

    output = capsys.readouterr().out
    first_line, traceback_text = output.split('\n', 1)
    parsed = _parse_line(first_line)

    assert parsed['level'] == 'ERROR'
    assert parsed['event'] == 'auth.failed'
    assert parsed['message'] == 'Failed to handle'
    assert 'Traceback (most recent call last)' in traceback_text
    assert 'ValueError: boom' in traceback_text


def test_file_output_uses_rotation_settings(tmp_path: Path) -> None:
    """Вывод в файл: ротация по max_bytes и backup_count из настроек."""
    log_file = tmp_path / 'logs' / 'app.log'
    configure_logging(
        level='INFO',
        output='file',
        log_file=log_file,
        max_bytes=1024,
        backup_count=2,
    )
    get_logger('tests.file').info('To file', extra={'event': 'demo.file'})

    (handler,) = logging.getLogger().handlers
    assert isinstance(handler, RotatingFileHandler)
    assert handler.maxBytes == 1024
    assert handler.backupCount == 2
    assert _parse_line(log_file.read_text(encoding='utf-8'))['message'] == 'To file'


def test_both_outputs_write_console_and_file(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """LOG_OUTPUT=both пишет событие и в консоль, и в файл."""
    log_file = tmp_path / 'app.log'
    configure_logging(level='INFO', output='both', log_file=log_file)
    get_logger('tests.both').info('Both', extra={'event': 'demo.both'})

    console = _parse_line(capsys.readouterr().out)
    file_line = _parse_line(log_file.read_text(encoding='utf-8'))

    assert console['message'] == 'Both'
    assert file_line['message'] == 'Both'


def test_configure_logging_reads_settings_by_default(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Без явных аргументов значения берутся из settings."""
    log_file = tmp_path / 'app.log'
    monkeypatch.setattr(settings, 'log_output', 'file')
    monkeypatch.setattr(settings, 'log_file', log_file)
    monkeypatch.setattr(settings, 'log_max_bytes', 2048)
    monkeypatch.setattr(settings, 'log_backup_count', 3)
    monkeypatch.setattr(settings, 'log_level', 'DEBUG')

    configure_logging()

    (handler,) = logging.getLogger().handlers
    assert isinstance(handler, RotatingFileHandler)
    assert handler.baseFilename == str(log_file)
    assert handler.maxBytes == 2048
    assert handler.backupCount == 3
    assert logging.getLogger().level == logging.DEBUG


def test_relative_log_file_resolves_from_project_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Относительный LOG_FILE считается от корня проекта, а не от cwd."""
    project_root = tmp_path / 'project'
    cwd = tmp_path / 'cwd'
    project_root.mkdir()
    cwd.mkdir()
    monkeypatch.setattr(core_logging, 'PROJECT_ROOT', project_root)
    monkeypatch.chdir(cwd)

    configure_logging(level='INFO', output='file', log_file=Path('nested/app.log'))

    (handler,) = logging.getLogger().handlers
    assert isinstance(handler, RotatingFileHandler)
    assert handler.baseFilename == str(project_root / 'nested' / 'app.log')


def test_console_output_has_no_ansi_codes_when_not_tty(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Когда вывод не в терминал, цветовых кодов нет."""
    configure_logging(level='INFO', output='console')
    get_logger('tests.plain').error('Plain', extra={'event': 'demo.plain'})

    output = capsys.readouterr().out

    assert '\033[' not in output


def test_formatter_colorizes_level_and_source() -> None:
    """LogFormatter(color=True) окрашивает уровень и источник, а не сообщение."""
    record = logging.LogRecord(
        'tests.color', logging.ERROR, __file__, 1, 'Boom', (), None
    )

    line = LogFormatter(color=True).format(record)

    assert re.search(r'\033\[31mERROR {3}\033\[0m', line)
    assert '\033[34msystem\033[0m' in line
    assert 'Boom' in line


def test_uvicorn_loggers_propagate_to_root() -> None:
    """Логгеры uvicorn сводятся в корневой логгер: свои handler'ы снимаются."""
    own_handlers = []
    for name in ('uvicorn', 'uvicorn.error', 'uvicorn.access'):
        handler = logging.NullHandler()
        logging.getLogger(name).addHandler(handler)
        own_handlers.append((name, handler))

    configure_logging(level='INFO', output='console')

    for name, handler in own_handlers:
        uvicorn_logger = logging.getLogger(name)
        assert handler not in uvicorn_logger.handlers
        assert uvicorn_logger.handlers == []
        assert uvicorn_logger.propagate is True


def test_library_loggers_mask_emails(capsys: pytest.CaptureFixture[str]) -> None:
    """Email в логгерах fastapi_fullauth маскируется, включая аргументы."""
    configure_logging(level='INFO', output='console')
    get_logger('fastapi_fullauth.login').warning(
        'Login failed; invalid password: user@example.com'
    )
    get_logger('fastapi_fullauth.register').warning(
        'Registration rejected; email exists: %s', 'other@example.com'
    )

    output = capsys.readouterr().out

    assert 'user@example.com' not in output
    assert 'other@example.com' not in output
    assert output.count('***@***') == 2
