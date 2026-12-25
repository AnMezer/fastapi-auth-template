from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi_fullauth.types import RefreshToken as RefreshTokenRecord

FAMILY_ID = '11111111-1111-1111-1111-111111111111'
OTHER_FAMILY_ID = '22222222-2222-2222-2222-222222222222'
USER_AGENT = 'pytest-agent/1.0'
IP_ADDRESS = '127.0.0.1'
LIVE_TTL = timedelta(days=7)
EXPIRED_TTL = timedelta(days=-1)


def build_refresh_token_record(
    user_id: UUID,
    token: str,
    *,
    family_id: str = FAMILY_ID,
    ttl: timedelta = LIVE_TTL,
    revoked: bool = False,
    user_agent: str | None = USER_AGENT,
    ip_address: str | None = IP_ADDRESS,
) -> RefreshTokenRecord:
    """Собирает запись refresh-токена для сохранения через адаптер."""
    return RefreshTokenRecord(
        token=token,
        user_id=user_id,
        expires_at=datetime.now(UTC) + ttl,
        family_id=family_id,
        revoked=revoked,
        user_agent=user_agent,
        ip_address=ip_address,
    )
