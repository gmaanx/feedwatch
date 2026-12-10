import asyncio
import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from app.config import get_settings
from app.db.models import User
from app.db.session import dispose_engine, get_session_factory
from app.logging_config import configure_logging, get_logger
from app.security.auth import hash_password


async def seed_admin_user() -> bool:
    """Create the initial administrator account if it does not already exist."""
    settings = get_settings()
    logger = get_logger(__name__)
    factory = get_session_factory()
    async with factory() as session:
        existing = await session.scalar(
            select(User).where(User.username == settings.admin_username)
        )
        if existing is not None:
            logger.info("admin_seed_skipped_exists", username=settings.admin_username)
            return False

        now = datetime.now(UTC)
        admin = User(
            id=uuid.uuid4(),
            username=settings.admin_username,
            email=settings.admin_email,
            password_hash=hash_password(settings.admin_initial_password),
            is_active=True,
            is_admin=True,
            created_at=now,
            updated_at=now,
        )
        session.add(admin)
        await session.commit()
        logger.info("admin_seed_created", username=settings.admin_username)
        return True


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    try:
        await seed_admin_user()
    finally:
        await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())
