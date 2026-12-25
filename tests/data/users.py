from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class UserData:
    """Учётные данные тестового пользователя."""

    email: str
    password: str

    def as_payload(self) -> dict[str, str]:
        """Тело запроса /auth/register или /auth/login."""
        return {'email': self.email, 'password': self.password}


PRIMARY_USER = UserData(email='primary.user@example.com', password='StrongPass123')
SECOND_USER = UserData(email='second.user@example.com', password='AnotherPass456')
SUPERUSER = UserData(email='superuser@example.com', password='SuperuserPass789')

# Email в другом регистре: для проверки нормализации при создании и поиске пользователя.
UPPERCASE_EMAIL_USER = UserData(
    email=PRIMARY_USER.email.upper(), password='OtherPass000'
)

UNKNOWN_EMAIL = 'unknown.user@example.com'
WRONG_PASSWORD = 'WrongPassword999'

# Некорректные email.
INVALID_EMAILS = ('not-an-email', 'missing@', '@example.com', 'user example.com')
# Пароли короче минимальной длины.
INVALID_PASSWORDS = ('short', '', '1234567')

ROLE_ADMIN = 'admin'
ROLE_USER = 'user'
