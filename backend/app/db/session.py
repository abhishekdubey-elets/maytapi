"""Async database engine and session factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings

# In tests each coroutine may run on a fresh event loop; a NullPool avoids reusing an asyncpg connection
# bound to a closed loop. In all other environments use a real connection pool.
if settings.env == "test":
    _engine: AsyncEngine = create_async_engine(
        settings.sqlalchemy_url, echo=settings.db_echo, poolclass=NullPool, future=True
    )
else:
    _engine = create_async_engine(
        settings.sqlalchemy_url,
        echo=settings.db_echo,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_pre_ping=True,
        pool_recycle=1800,
        future=True,
    )

SessionFactory: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=_engine, expire_on_commit=False, autoflush=False, class_=AsyncSession
)


def get_engine() -> AsyncEngine:
    return _engine


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    """Provide a transactional session scope for scripts/workers.

    Commits on success, rolls back on error, always closes.
    """
    session = SessionFactory()
    try:
        yield session
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close()


async def get_db() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency yielding a session. Transaction is managed by the Unit of Work / service."""
    async with SessionFactory() as session:
        yield session


async def dispose_engine() -> None:
    await _engine.dispose()
