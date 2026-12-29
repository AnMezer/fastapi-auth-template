from fastapi_fullauth.adapters import SQLAlchemyAdapter
from fastapi_fullauth.config import FullAuthConfig
from fastapi_fullauth.fullauth import FullAuth
from fastapi_fullauth.validators import PasswordValidator

from src.core.config import settings
from src.core.db import session_maker
from src.crud.users import UserCRUD
from src.models.user import RefreshToken, Role, User, UserRole

adapter = SQLAlchemyAdapter(
    session_maker=session_maker,
    user_model=User,
    refresh_token_model=RefreshToken,
    role_model=Role,
    user_role_model=UserRole,
)


def _auth_config() -> FullAuthConfig:
    """Собирает конфиг FullAuth: JWT, сроки токенов, пароли и redis-бэкенды."""
    config = FullAuthConfig(
        SECRET_KEY=settings.secret_key,
        JWT_ISSUER=settings.jwt_issuer,
        JWT_AUDIENCE=settings.jwt_audience,
        ACCESS_TOKEN_EXPIRE_MINUTES=settings.access_token_expire_minutes,
        REFRESH_TOKEN_EXPIRE_DAYS=settings.refresh_token_expire_days,
        JWT_LEEWAY_SECONDS=settings.jwt_leeway_seconds,
        PASSWORD_MIN_LENGTH=settings.password_min_length,
    )
    if not settings.redis_enabled:
        return config
    return config.model_copy(
        update={
            'REDIS_URL': settings.redis_url,
            'BLACKLIST_BACKEND': 'redis',
            'LOCKOUT_BACKEND': 'redis',
            'RATE_LIMIT_BACKEND': 'redis',
        }
    )


def _password_validator(config: FullAuthConfig) -> PasswordValidator:
    """Собирает валидатор паролей из настроек и конфига библиотеки."""
    return PasswordValidator(
        min_length=settings.password_min_length,
        max_length=config.PASSWORD_MAX_LENGTH,
        require_uppercase=settings.password_require_uppercase,
        require_lowercase=settings.password_require_lowercase,
        require_digit=settings.password_require_digit,
        require_special=settings.password_require_special,
    )


_auth_config_value = _auth_config()
fullauth = FullAuth(
    adapter=adapter,
    config=_auth_config_value,
    password_validator=_password_validator(_auth_config_value),
)
users_crud = UserCRUD(adapter=adapter)
