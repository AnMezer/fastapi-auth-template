import math

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi_fullauth.exceptions import (
    AccountLockedError,
    AuthenticationError,
    AuthorizationError,
    FullAuthError,
    InvalidPasswordError,
    TokenError,
    UserAlreadyExistsError,
)
from fastapi_fullauth.exceptions import UserNotFoundError as FullAuthUserNotFoundError
from redis.exceptions import RedisError
from sqlalchemy.exc import (
    IntegrityError,
    InterfaceError,
    OperationalError,
    SQLAlchemyError,
)

from src.core.logging import get_logger
from src.exceptions.base import APIError

logger = get_logger(__name__)

_INTERNAL_ERROR_MESSAGE = 'Внутренняя ошибка сервера'
_CONFLICT_MESSAGE = 'Конфликт данных'
_UNAVAILABLE_MESSAGE = 'Сервис временно недоступен'
_SECRET_FIELDS = frozenset(
    {
        'password',
        'current_password',
        'new_password',
        'refresh_token',
        'access_token',
        'token',
    }
)


def _request_fields(request: Request) -> dict[str, object]:
    """Поля запроса для структурированного лога ошибки."""
    return {'method': request.method, 'path': request.url.path}


def _internal_error() -> APIError:
    """Заготовка ошибки 500, чтобы не светить внутренние детали."""
    return APIError(status.HTTP_500_INTERNAL_SERVER_ERROR, _INTERNAL_ERROR_MESSAGE)


def _error_response(error: APIError) -> JSONResponse:
    """Ответ с ошибкой в едином формате ``{"detail": ...}``."""
    return JSONResponse(
        status_code=error.status_code,
        content={'detail': error.message},
        headers=error.headers,
    )


def _fullauth_error(exc: FullAuthError) -> APIError:
    """Переводит исключение fastapi_fullauth в APIError."""
    if isinstance(exc, FullAuthUserNotFoundError):
        return APIError(status.HTTP_404_NOT_FOUND, 'Объект не найден')
    if isinstance(exc, UserAlreadyExistsError):
        return APIError(status.HTTP_409_CONFLICT, 'Пользователь уже существует')
    if isinstance(exc, AuthenticationError | AccountLockedError | TokenError):
        return APIError(
            status.HTTP_401_UNAUTHORIZED,
            'Требуется аутентификация',
            {'WWW-Authenticate': 'Bearer'},
        )
    if isinstance(exc, AuthorizationError):
        return APIError(status.HTTP_403_FORBIDDEN, 'Недостаточно прав')
    if isinstance(exc, InvalidPasswordError):
        return APIError(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc))
    return APIError(status.HTTP_400_BAD_REQUEST, 'Некорректный запрос')


def _json_safe(value: object) -> object:
    """Заменяет NaN/Infinity на строки: json.dumps падает на не-конечных float."""
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_json_safe(item) for item in value]
    return value


def _hide_secret_inputs(details: list[dict[str, object]]) -> list[dict[str, object]]:
    """Убирает input из деталей 422 для полей с паролями и токенами."""
    hidden: list[dict[str, object]] = []
    for detail in details:
        loc = detail.get('loc')
        if isinstance(loc, tuple | list) and any(
            str(part) in _SECRET_FIELDS for part in loc
        ):
            detail = {key: value for key, value in detail.items() if key != 'input'}
        hidden.append(detail)
    return hidden


async def validation_error_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """422 FastAPI с безопасной сериализацией деталей (NaN/Infinity в input)."""
    details = _json_safe(
        jsonable_encoder(_hide_secret_inputs(exc.errors()))  # type: ignore[arg-type]
    )
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={'detail': details},
    )


async def api_error_handler(request: Request, exc: APIError) -> JSONResponse:
    """Доменная ошибка: 4xx — WARNING, 5xx — ERROR с трейсбэком."""
    is_server_error = exc.status_code >= 500
    log = logger.error if is_server_error else logger.warning
    log(
        exc.message,
        extra={
            'event': 'api.error',
            'status': exc.status_code,
            **_request_fields(request),
        },
        exc_info=exc if is_server_error else None,
    )
    return _error_response(exc)


async def integrity_error_handler(
    request: Request, exc: IntegrityError
) -> JSONResponse:
    """Нарушение целостности БД."""
    logger.warning(
        'Нарушение целостности данных',
        extra={'event': 'db.integrity_error', **_request_fields(request)},
    )
    return _error_response(APIError(status.HTTP_409_CONFLICT, _CONFLICT_MESSAGE))


async def db_unavailable_handler(
    request: Request, exc: OperationalError | InterfaceError
) -> JSONResponse:
    """БД недоступна (обрыв соединения, отказ) → 503: клиенту без деталей."""
    logger.error(
        'База данных недоступна',
        extra={'event': 'db.unavailable', **_request_fields(request)},
        exc_info=exc,
    )
    return _error_response(
        APIError(status.HTTP_503_SERVICE_UNAVAILABLE, _UNAVAILABLE_MESSAGE)
    )


async def redis_unavailable_handler(request: Request, exc: RedisError) -> JSONResponse:
    """Redis недоступен (ошибка или таймаут) -> 503: клиенту без деталей."""
    logger.error(
        'Redis недоступен',
        extra={'event': 'redis.unavailable', **_request_fields(request)},
        exc_info=exc,
    )
    return _error_response(
        APIError(status.HTTP_503_SERVICE_UNAVAILABLE, _UNAVAILABLE_MESSAGE)
    )


async def sqlalchemy_error_handler(
    request: Request, exc: SQLAlchemyError
) -> JSONResponse:
    """Ошибка БД → 500: трейсбэк в лог, клиенту — только заглушка."""
    logger.error(
        'Ошибка базы данных',
        extra={'event': 'db.error', **_request_fields(request)},
        exc_info=exc,
    )
    return _error_response(_internal_error())


async def fullauth_error_handler(request: Request, exc: FullAuthError) -> JSONResponse:
    """Исключение fastapi_fullauth вне его роутеров."""
    error = _fullauth_error(exc)
    logger.warning(
        str(exc),
        extra={
            'event': 'auth.error',
            'status': error.status_code,
            **_request_fields(request),
        },
    )
    return _error_response(error)


async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Непредвиденная ошибка → 500: трейсбэк в лог."""
    logger.error(
        'Непредвиденная ошибка',
        extra={'event': 'app.unhandled_error', **_request_fields(request)},
        exc_info=exc,
    )
    return _error_response(_internal_error())


def register_exception_handlers(app: FastAPI) -> None:
    """Регистрирует переводы исключений в HTTP-ответы и их логирование."""
    app.add_exception_handler(
        RequestValidationError,
        validation_error_handler,  # type: ignore[arg-type]
    )
    app.add_exception_handler(
        APIError,
        api_error_handler,  # type: ignore[arg-type]
    )
    app.add_exception_handler(
        IntegrityError,
        integrity_error_handler,  # type: ignore[arg-type]
    )
    app.add_exception_handler(
        OperationalError,
        db_unavailable_handler,  # type: ignore[arg-type]
    )
    app.add_exception_handler(
        InterfaceError,
        db_unavailable_handler,  # type: ignore[arg-type]
    )
    app.add_exception_handler(
        SQLAlchemyError,
        sqlalchemy_error_handler,  # type: ignore[arg-type]
    )
    app.add_exception_handler(
        RedisError,
        redis_unavailable_handler,  # type: ignore[arg-type]
    )
    app.add_exception_handler(
        FullAuthError,
        fullauth_error_handler,  # type: ignore[arg-type]
    )
    app.add_exception_handler(Exception, unhandled_error_handler)
