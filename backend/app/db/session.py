import hashlib
from collections.abc import AsyncGenerator
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import get_settings

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        settings = get_settings()
        _engine = create_async_engine(
            settings.database_url,
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
            pool_pre_ping=True,
            pool_recycle=1800,
        )
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _session_factory


async def dispose_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    factory = get_session_factory()
    async with factory() as session:
        yield session


def source_advisory_lock_key(source_id: UUID, namespace: str = "scheduler") -> int:
    digest = hashlib.sha256(f"feedwatch:{namespace}:{source_id}".encode()).digest()
    raw = int.from_bytes(digest[:8], byteorder="big", signed=True)
    return raw


async def acquire_source_xact_lock(session: AsyncSession, source_id: UUID) -> None:
    key = source_advisory_lock_key(source_id, namespace="persist")
    await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})


async def try_acquire_source_session_lock(session: AsyncSession, source_id: UUID) -> bool:
    key = source_advisory_lock_key(source_id, namespace="scheduler")
    result = await session.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": key})
    return bool(result.scalar())


async def release_source_session_lock(session: AsyncSession, source_id: UUID) -> bool:
    key = source_advisory_lock_key(source_id, namespace="scheduler")
    result = await session.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
    return bool(result.scalar())
