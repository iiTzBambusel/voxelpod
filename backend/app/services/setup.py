"""First-run setup wizard token lifecycle and atomic admin creation."""

from __future__ import annotations

import asyncio
import hmac
import logging
import secrets

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.models.auth import User, UserSession
from app.services.auth import create_session, create_user

logger = logging.getLogger("voxelpod.setup")


class SetupAlreadyCompletedError(RuntimeError):
    """Raised when initial setup is attempted after an account already exists."""


class InvalidSetupTokenError(PermissionError):
    """Raised when the provided first-run setup token does not match."""


class SetupManager:
    """Manages the one-time startup setup token for initial admin creation."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._token: str | None = None

    async def initialize(self, session_factory: async_sessionmaker[AsyncSession]) -> str | None:
        """Generate and log a one-time setup token if no user exists yet."""
        async with session_factory() as db:
            count = await self._count_users(db)

        if count > 0:
            self._token = None
            return None

        token = secrets.token_urlsafe(24)
        self._token = token
        logger.warning(
            "========================================================================\n"
            "VoxelPod First-Run Setup Required\n"
            "One-Time Setup Token: %s\n"
            "Open the web dashboard to create the initial administrator account.\n"
            "========================================================================",
            token,
        )
        return token

    async def is_setup_required(self, db: AsyncSession) -> bool:
        """Return True if no user accounts exist in the database."""
        return (await self._count_users(db)) == 0

    async def complete_setup(
        self,
        db: AsyncSession,
        *,
        setup_token: str,
        username: str,
        password: str,
        settings: Settings,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> tuple[User, str, UserSession]:
        """Validate the one-time setup token and create the initial admin account."""
        async with self._lock:
            if (await self._count_users(db)) > 0:
                self._token = None
                raise SetupAlreadyCompletedError("Initial setup has already been completed.")

            expected = self._token
            provided = setup_token.strip()
            if not expected or not hmac.compare_digest(provided, expected):
                raise InvalidSetupTokenError("Invalid setup token.")

            user = await create_user(db, username=username, password=password, role="admin")
            raw_session_token, session_obj = await create_session(
                db,
                user,
                settings,
                ip_address=ip_address,
                user_agent=user_agent,
            )
            self._token = None
            return user, raw_session_token, session_obj

    @staticmethod
    async def _count_users(db: AsyncSession) -> int:
        result = await db.execute(select(func.count(User.id)))
        return int(result.scalar_one())
