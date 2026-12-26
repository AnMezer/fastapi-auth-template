from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Ответ health-check: сервис доступен или нет."""

    status: Literal['ok', 'unavailable']
