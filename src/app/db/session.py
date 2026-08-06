from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings

settings = get_settings()
engine = create_async_engine(settings.database_url, echo=False)
async_session_factory = async_sessionmaker(engine, expire_on_commit=False)

# Arbitrary fixed int64 key identifying this app's startup-seeding critical
# section - see bootstrap_lock() below. Only needs to be unique within this
# database; picked once and never reused for anything else.
_BOOTSTRAP_LOCK_KEY = 727100010


async def get_async_session() -> AsyncIterator[AsyncSession]:
    async with async_session_factory() as session:
        yield session


@asynccontextmanager
async def bootstrap_lock() -> AsyncIterator[None]:
    """Serializes startup seeding (seed_rbac_defaults(), load_runtime_settings())
    across replicas that boot at the same time, via a Postgres session-scoped
    advisory lock held on one connection for the block's duration. Without
    this, two processes starting concurrently can both see "singleton/unique
    row missing," both attempt to INSERT it, and one crashes on boot with an
    IntegrityError - previously an accepted, documented single-replica-only
    risk (see docs/DECISIONS.md), now fixed for the general case."""
    async with engine.connect() as conn:
        await conn.execute(text("SELECT pg_advisory_lock(:key)"), {"key": _BOOTSTRAP_LOCK_KEY})
        try:
            yield
        finally:
            await conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": _BOOTSTRAP_LOCK_KEY})
