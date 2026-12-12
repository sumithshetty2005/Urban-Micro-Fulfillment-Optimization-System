"""JWT authentication, role guards, and Redis-backed SlowAPI limiter."""

from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from passlib.context import CryptContext
from slowapi import Limiter

from backend.config import settings
from backend.database.models import User, UserRole
from backend.database.session import SessionLocal

password_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)


def hash_password(password: str) -> str:
    return password_context.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return password_context.verify(password, hashed)
    except (ValueError, TypeError):
        return False


def _make_token(user: User, token_type: str, lifetime: timedelta) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": str(user.id),
            "role": user.role.value,
            "tenant_id": user.tenant_id,
            "type": token_type,
            "iat": now,
            "exp": now + lifetime,
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )


def create_token_pair(user: User) -> dict[str, str]:
    return {
        "access_token": _make_token(
            user, "access", timedelta(minutes=settings.access_token_minutes)
        ),
        "refresh_token": _make_token(user, "refresh", timedelta(days=settings.refresh_token_days)),
        "token_type": "bearer",
    }


def decode_token(token: str, expected_type: str | None = None) -> dict:
    claims = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    if expected_type and claims.get("type") != expected_type:
        raise jwt.InvalidTokenError("Invalid token type")
    return claims


async def get_current_user(token: str | None = Depends(oauth2_scheme)) -> User:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if not token:
        raise unauthorized
    try:
        claims = decode_token(token, "access")
        user_id = int(claims["sub"])
    except (jwt.PyJWTError, KeyError, TypeError, ValueError):
        raise unauthorized
    async with SessionLocal() as session:
        user = await session.get(User, user_id)
    if user is None or not user.is_active:
        raise unauthorized
    return user


def require_roles(*roles: UserRole):
    allowed = set(roles)

    async def guard(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient role")
        return user

    return guard


def rate_limit_key(request) -> str:
    authorization = request.headers.get("authorization", "")
    if authorization.lower().startswith("bearer "):
        try:
            claims = decode_token(authorization.split(None, 1)[1])
            if claims.get("sub"):
                return f"user:{claims['sub']}"
        except jwt.PyJWTError:
            pass
    client = getattr(request, "client", None)
    return f"ip:{client.host if client else 'unknown'}"


limiter = Limiter(
    key_func=rate_limit_key, storage_uri=settings.redis_url, headers_enabled=True, default_limits=[]
)
