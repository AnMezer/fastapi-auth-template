from fastapi_fullauth.fullauth import FullAuth
from httpx import AsyncClient

from tests.data.users import UserData

USERS_PREFIX = '/api/v1/users'
AUTH_PREFIX = '/api/v1/auth'
JSON_HEADERS = {'Content-Type': 'application/json'}
NEW_PASSWORD = 'NewStrongPass123'
WEAK_PASSWORDS = ('short', '')

# Невалидные тела смены пароля: null и нестроковые типы (422 от Pydantic).
INVALID_CHANGE_PASSWORD_PAYLOADS: tuple[dict[str, object], ...] = (
    {},
    {'new_password': None},
    {'current_password': None, 'new_password': None},
    {'current_password': 123, 'new_password': NEW_PASSWORD},
    {'current_password': 'StrongPass123', 'new_password': 12345678},
    {'current_password': ['x'], 'new_password': NEW_PASSWORD},
)

# Без текущего пароля, null или пустой: библиотека считает его неверным (400).
MISSING_CURRENT_PASSWORD_PAYLOADS: tuple[dict[str, object], ...] = (
    {'new_password': NEW_PASSWORD},
    {'current_password': None, 'new_password': NEW_PASSWORD},
    {'current_password': '', 'new_password': NEW_PASSWORD},
)

# Сырые тела: битый JSON, NaN/Infinity (json.loads их принимает), не объект.
RAW_INVALID_BODIES: tuple[str, ...] = (
    '{',
    'not json at all',
    '{"current_password": "StrongPass123", "new_password": NaN}',
    '{"current_password": NaN, "new_password": "NewStrongPass123"}',
    '{"current_password": "StrongPass123", "new_password": Infinity}',
    '[]',
    'null',
)

# Невалидные тела PATCH: null, пустые строки, нестроковые типы, лишние поля.
INVALID_USER_UPDATE_PAYLOADS: tuple[dict[str, object], ...] = (
    {'email': None},
    {'is_active': None},
    {'is_verified': None},
    {'email': ''},
    {'email': 'not-an-email'},
    {'email': 123},
    {'is_active': 'maybe'},
    {'is_active': []},
    {'is_superuser': True},
)

# Сырые тела PATCH: битый JSON, NaN/Infinity (json.loads их принимает), не объект.
RAW_INVALID_USER_UPDATE_BODIES: tuple[str, ...] = (
    '{',
    'not json at all',
    '{"is_active": NaN}',
    '{"is_verified": Infinity}',
    '{"email": NaN}',
    '[]',
    'null',
)


def token_for(fullauth: FullAuth, user_id: object) -> str:
    """Access-токен для пользователя с заданным id."""
    return fullauth.token_engine.create_access_token(user_id=str(user_id))


def auth_headers(token: str) -> dict[str, str]:
    """Заголовок Authorization с Bearer-токеном."""
    return {'Authorization': f'Bearer {token}'}


async def login_tokens(client: AsyncClient, data: UserData) -> dict[str, str]:
    """Логинится через API и возвращает тело ответа с токенами."""
    response = await client.post(f'{AUTH_PREFIX}/login', json=data.as_payload())
    assert response.status_code == 200
    return response.json()
