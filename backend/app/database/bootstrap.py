from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.permissions import DEFAULT_ROLES
from app.core.security import hash_password
from app.models.entities import Role, User


async def bootstrap_roles_and_admin(session: AsyncSession) -> None:
    roles: dict[str, Role] = {}
    for name, permissions in DEFAULT_ROLES.items():
        role = await session.scalar(select(Role).where(Role.name == name))
        if role is None:
            role = Role(name=name, permissions=permissions)
            session.add(role)
            await session.flush()
        roles[name] = role
    settings = get_settings()
    email = settings.bootstrap_admin_email.casefold()
    if await session.scalar(select(User).where(User.email == email)) is None:
        session.add(
            User(
                email=email,
                password_hash=hash_password(settings.bootstrap_admin_password.get_secret_value()),
                role_id=roles["admin"].id,
            )
        )
    await session.commit()


async def bootstrap_admin(session: AsyncSession) -> None:
    """Backward-compatible entry point for existing tests and setup scripts."""
    await bootstrap_roles_and_admin(session)
