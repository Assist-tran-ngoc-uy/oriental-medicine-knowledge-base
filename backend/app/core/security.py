from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from jose import JWTError, jwt

from app.core.config import get_settings

ALGORITHM = "HS256"
_password_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


@dataclass(frozen=True)
class TokenClaims:
    user_id: UUID
    token_type: Literal["access", "refresh"]
    token_version: int
    jti: UUID


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int


def _create_token(
    user_id: UUID,
    role: str,
    token_version: int,
    token_type: Literal["access", "refresh"],
    expires: datetime,
) -> str:
    now = datetime.now(UTC)
    return str(
        jwt.encode(
            {
                "sub": str(user_id),
                "role": role,
                "typ": token_type,
                "ver": token_version,
                "jti": str(uuid4()),
                "iat": now,
                "exp": expires,
            },
            get_settings().secret_key.get_secret_value(),
            algorithm=ALGORITHM,
        )
    )


def create_token_pair(user_id: UUID, role: str, token_version: int) -> TokenPair:
    settings = get_settings()
    now = datetime.now(UTC)
    access_seconds = settings.access_token_minutes * 60
    return TokenPair(
        access_token=_create_token(
            user_id,
            role,
            token_version,
            "access",
            now + timedelta(seconds=access_seconds),
        ),
        refresh_token=_create_token(
            user_id,
            role,
            token_version,
            "refresh",
            now + timedelta(days=settings.refresh_token_days),
        ),
        expires_in=access_seconds,
    )


def decode_token(token: str, expected_type: Literal["access", "refresh"]) -> TokenClaims | None:
    try:
        payload = jwt.decode(
            token, get_settings().secret_key.get_secret_value(), algorithms=[ALGORITHM]
        )
        token_type = payload["typ"]
        if token_type != expected_type:
            return None
        return TokenClaims(
            user_id=UUID(payload["sub"]),
            token_type=token_type,
            token_version=int(payload["ver"]),
            jti=UUID(payload["jti"]),
        )
    except (JWTError, KeyError, TypeError, ValueError):
        return None


def validate_runtime_security() -> None:
    settings = get_settings()
    if settings.app_env == "development":
        return
    secret = settings.secret_key.get_secret_value()
    bootstrap_password = settings.bootstrap_admin_password.get_secret_value()  # noqa: S105
    if len(secret) < 32 or "change-me" in secret.casefold():
        raise RuntimeError(
            "SECRET_KEY production phải có ít nhất 32 ký tự và không dùng giá trị mẫu"
        )
    if bootstrap_password == "change-this-password":  # noqa: S105
        raise RuntimeError("BOOTSTRAP_ADMIN_PASSWORD production chưa được thay đổi")
