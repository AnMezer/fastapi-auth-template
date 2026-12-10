from fastapi import FastAPI
from fastapi_fullauth import FullAuth, FullAuthConfig
from fastapi_fullauth.adapters import SQLAlchemyAdapter

from src.core.db import session_maker
from src.models.user import RefreshToken, Role, User, UserRole

app = FastAPI()

adapter = SQLAlchemyAdapter(
    session_maker=session_maker,
    user_model=User,
    refresh_token_model=RefreshToken,
    role_model=Role,
    user_role_model=UserRole,
)

fullauth = FullAuth(
    adapter=adapter,
    config=FullAuthConfig(
        SECRET_KEY='your-super-secret-key-at-least-32-chars'
    ),
)

fullauth.init_app(app)
