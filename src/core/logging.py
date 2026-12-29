"""Логирование приложения на logging.

Формат записи: ``время | уровень | источник | событие | поля | сообщение``.
Колонки делит ``' | '``, поля — это ``key=value`` через пробел, поэтому строку
удобно и читать глазами, и разбирать парсером. Если полей нет, колонка ``поля``
не выводится и строка состоит из пяти колонок. Реальный вывод выравнивает
колонки по ширине, здесь примеры сокращены до схемы::

    2026-01-01 12:00:00.123+03:00 | INFO    | system | app.started | Запуск
    2026-01-01 12:00:01.456+03:00 | WARNING | user   | login.failed | Нет доступа
    2026-01-01 12:00:02.789+03:00 | WARNING | user   | login | user_id=3f2a | Отказ

Пример использования::

    from src.core.logging import get_logger, log_context, configure_logging
    configure_logging()  # один раз при старте приложения
    logger = get_logger(__name__)

    # Источник system: пользователь неизвестен.
    logger.info('Приложение запущено', extra={'event': 'app.started'})

    # Источник user: появились user_id и user_roles в колонке полей.
    with log_context(user_id=user.id, user_roles=['admin']):
        logger.warning('Неверный пароль', extra={'event': 'auth.login_failed'})

    # log_context не подключается к запросам автоматически: его явно
    # используют фон, скрипты и другой код, который сам управляет контекстом.

    # Ошибка: трейсбэк добавляется следующими строками после записи.
    try:
        await create_superuser(...)
    except Exception:
        logger.exception(
            'Не удалось создать суперюзера',
            extra={'event': 'superuser.create_failed'},
        )
"""

import logging
import re
import sys
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Literal

from src.core.config import PROJECT_ROOT, settings

LogOutput = Literal['console', 'file', 'both']
EventSource = Literal['user', 'system']

# Поля контекста (log_context), которые попадают в каждую запись.
_context: ContextVar[dict[str, object] | None] = ContextVar('log_context', default=None)

# Атрибуты LogRecord, которые не считаются пользовательскими полями (extra).
_STANDARD_ATTRS = frozenset(
    logging.LogRecord('', logging.INFO, '', 0, '', (), None).__dict__
) | {'message', 'asctime'}

# Цвета ANSI для консоли: колонки «уровень» и «источник».
_RESET = '\033[0m'
_LEVEL_COLORS = {
    'DEBUG': '\033[90m',
    'INFO': '\033[32m',
    'WARNING': '\033[33m',
    'ERROR': '\033[31m',
    'CRITICAL': '\033[1;31m',
}
_SOURCE_COLORS = {'user': '\033[36m', 'system': '\033[34m'}

# Маскировка email в сообщениях логгеров fastapi_fullauth: PII не попадает в лог.
_EMAIL_RE = re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}')
_MASKED_EMAIL = '***@***'
_LIBRARY_LOGGER_PREFIX = 'fastapi_fullauth'


def get_logger(name: str) -> logging.Logger:
    """Возвращает логгер приложения."""
    return logging.getLogger(name)


@contextmanager
def log_context(**fields: object) -> Iterator[None]:
    """Добавляет поля в контекст логирования на время блока.

    Пример: ``with log_context(user_id=user.id, user_roles=['admin']): ...``.
    Поля из ``extra`` в вызове логгера имеют приоритет над контекстом.
    HTTP-ручки контекст автоматически не заполняют: его задаёт вызывающий код.
    """
    token = _context.set({**(_context.get() or {}), **fields})
    try:
        yield
    finally:
        _context.reset(token)


def _format_value(value: object) -> str:
    """Значение поля в одну строку: списки и кортежи — через запятую."""
    if isinstance(value, list | tuple | set):
        return ','.join(str(item) for item in value)
    return str(value)


def _timestamp(record: logging.LogRecord) -> str:
    """Время события локальное."""
    moment = datetime.fromtimestamp(record.created, tz=UTC).astimezone()
    return moment.isoformat(sep=' ', timespec='milliseconds')


def _format_exception(record: logging.LogRecord) -> str:
    """Трейсбэк исключения (если оно есть)."""
    if not record.exc_info:
        return ''
    return ''.join(traceback.format_exception(*record.exc_info)).rstrip()


def _record_parts(
    record: logging.LogRecord,
) -> tuple[str, EventSource, str, str, dict[str, object]]:
    """Разбирает запись на колонки: уровень, источник, событие, сообщение, поля."""
    extras = {
        key: value
        for key, value in record.__dict__.items()
        if key not in _STANDARD_ATTRS
    }
    event = extras.pop('event', None)
    fields = {**(_context.get() or {}), **extras}

    user_id = fields.get('user_id')
    source: EventSource = 'system' if user_id in (None, '') else 'user'
    return (
        record.levelname,
        source,
        str(event or record.name),
        record.getMessage(),
        fields,
    )


class LogFormatter(logging.Formatter):
    """Строка лога: ``время | уровень | источник | событие | поля | сообщение``.

    Поля внутри своей колонки — это ``key=value`` через пробел. Без полей
    колонка пропускается, и в строке остаётся пять колонок.
    """

    def __init__(self, *, color: bool = False) -> None:
        """Включает или выключает ANSI-цвета в колонках."""
        super().__init__()
        self.color = color

    def _paint(self, text: str, color: str) -> str:
        """Окрашивает колонку, если вывод идёт в терминал."""
        if not self.color or not color:
            return text
        return f'{color}{text}{_RESET}'

    def format(self, record: logging.LogRecord) -> str:
        """Собирает строку записи; трейсбэк исключения — следующими строками."""
        level, source, event, message, fields = _record_parts(record)
        kv = ' '.join(f'{key}={_format_value(value)}' for key, value in fields.items())

        columns = [
            _timestamp(record),
            self._paint(f'{level:<8}', _LEVEL_COLORS.get(level, '')),
            self._paint(f'{source:<6}', _SOURCE_COLORS.get(source, '')),
            f'{event:<24}',
        ]
        if kv:
            columns.append(kv)
        columns.append(message)
        line = ' | '.join(columns)
        exception = _format_exception(record)
        if exception:
            line = f'{line}\n{exception}'
        return line


class LibraryEmailFilter(logging.Filter):
    """Маскирует email в сообщениях логгеров fastapi_fullauth."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Заменяет email на ***@*** в сообщении записи библиотеки."""
        if not record.name.startswith(_LIBRARY_LOGGER_PREFIX):
            return True
        message = record.getMessage()
        masked = _EMAIL_RE.sub(_MASKED_EMAIL, message)
        if masked != message:
            record.msg = masked
            record.args = ()
        return True


def _build_handlers(
    output: LogOutput,
    log_file: Path | str,
    max_bytes: int,
    backup_count: int,
) -> list[logging.Handler]:
    """Обработчики под выбранный вывод: консоль, файл с ротацией или оба."""
    handlers: list[logging.Handler] = []

    if output in ('console', 'both'):
        console = logging.StreamHandler(sys.stdout)
        # Цвета только в терминале.
        console.setFormatter(LogFormatter(color=sys.stdout.isatty()))
        handlers.append(console)

    if output in ('file', 'both'):
        path = Path(log_file)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            path,
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding='utf-8',
        )
        file_handler.setFormatter(LogFormatter())
        handlers.append(file_handler)

    for handler in handlers:
        handler.addFilter(LibraryEmailFilter())

    return handlers


def configure_logging(
    *,
    level: str | int | None = None,
    output: LogOutput | None = None,
    log_file: Path | str | None = None,
    max_bytes: int | None = None,
    backup_count: int | None = None,
) -> None:
    """Настраивает корневой логгер и перенаправляет в него логгеры uvicorn.

    Параметры берутся из настроек приложения.

    Логгеры uvicorn перенаправляются в корневой, чтобы приложение и uvicorn
    писали события в одном формате и в одно место.
    """
    level = settings.log_level if level is None else level
    output = settings.log_output if output is None else output
    log_file = settings.log_file if log_file is None else log_file
    max_bytes = settings.log_max_bytes if max_bytes is None else max_bytes
    backup_count = settings.log_backup_count if backup_count is None else backup_count

    root = logging.getLogger()
    for existing in list(root.handlers):
        root.removeHandler(existing)
        existing.close()
    for handler in _build_handlers(output, log_file, max_bytes, backup_count):
        root.addHandler(handler)
    root.setLevel(level)

    for name in ('uvicorn', 'uvicorn.error', 'uvicorn.access'):
        uvicorn_logger = logging.getLogger(name)
        for existing in list(uvicorn_logger.handlers):
            uvicorn_logger.removeHandler(existing)
            existing.close()
        uvicorn_logger.propagate = True
