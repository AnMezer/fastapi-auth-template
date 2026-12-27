from fastapi import FastAPI

from src.api.endpoints import main_router
from src.api.endpoints.system import router as system_router
from src.core.config import settings
from src.core.logging import configure_logging
from src.exceptions import register_exception_handlers
from src.lifespan import lifespan
from src.services.auth import fullauth

configure_logging()


def create_app() -> FastAPI:
    """Создаёт приложение FastAPI: метаданные, docs, хендлеры, роутеры."""
    docs_enabled = settings.enable_docs
    app = FastAPI(
        title=settings.title,
        version=settings.version,
        description=settings.description,
        lifespan=lifespan,
        docs_url='/docs' if docs_enabled else None,
        redoc_url='/redoc' if docs_enabled else None,
        openapi_url='/openapi.json' if docs_enabled else None,
    )
    register_exception_handlers(app)
    fullauth.bind(app)
    app.include_router(main_router)
    app.include_router(system_router)
    return app


app = create_app()
