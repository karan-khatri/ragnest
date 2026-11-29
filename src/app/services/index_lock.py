"""Keeps document ingestion and Rebuild Index from writing at the same time.

A rebuild copies the index into a new collection and then switches to it, so a
document ingested into the old one midway would be lost at the switch. Any
number of ingestions may run together; a rebuild runs alone, and ingestions that
arrive during it wait for it to finish. In-process only, like the rebuild job
itself (services/reindex.py).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

_POLL_SECONDS = 0.2

# Plain counters rather than asyncio primitives: those bind to one event loop,
# and tests run each case on a fresh one.
_writers = 0
_rebuilding = False


@asynccontextmanager
async def writing() -> AsyncIterator[None]:
    """Held while one document's chunks are produced and stored."""
    global _writers
    while _rebuilding:
        await asyncio.sleep(_POLL_SECONDS)
    _writers += 1
    try:
        yield
    finally:
        _writers -= 1


@asynccontextmanager
async def rebuilding() -> AsyncIterator[None]:
    """Held for a whole rebuild. Stops new ingestions, then waits for the ones
    already running."""
    global _rebuilding
    while _rebuilding:
        await asyncio.sleep(_POLL_SECONDS)
    _rebuilding = True
    try:
        while _writers:
            await asyncio.sleep(_POLL_SECONDS)
        yield
    finally:
        _rebuilding = False
