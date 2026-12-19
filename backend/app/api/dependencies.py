from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import has_permission
from app.core.security import decode_token
from app.database.session import get_session
from app.models.entities import Role, User

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")
SessionDep = Annotated[AsyncSession, Depends(get_session)]


async def get_current_user(
    session: SessionDep, token: Annotated[str, Depends(oauth2_scheme)]
) -> User:
    claims = decode_token(token, "access")
    user = await session.get(User, claims.user_id) if claims else None
    if (
        user is None
        or not user.is_active
        or claims is None
        or claims.token_version != user.token_version
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Phiên đăng nhập không hợp lệ"
        )
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


async def ensure_permission(session: AsyncSession, user: User, permission: str) -> Role:
    role = await session.get(Role, user.role_id)
    if role is None or not has_permission(role.permissions, permission):
        raise HTTPException(status_code=403, detail=f"Thiếu quyền: {permission}")
    return role


def require_permission(permission: str) -> Callable[..., object]:
    async def dependency(session: SessionDep, user: CurrentUser) -> None:
        await ensure_permission(session, user, permission)

    return dependency
