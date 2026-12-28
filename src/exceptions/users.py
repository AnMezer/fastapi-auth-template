from fastapi import status

from src.exceptions.base import APIError


class UserNotFoundError(APIError):
    """Пользователь не найден."""

    def __init__(self) -> None:
        """Фиксирует 404 и текст ошибки для клиента."""
        super().__init__(status.HTTP_404_NOT_FOUND, 'Пользователь не найден')
