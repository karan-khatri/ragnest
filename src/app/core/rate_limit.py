from __future__ import annotations

from slowapi import Limiter
from slowapi.util import get_remote_address

# Keyed by client IP, in-memory (slowapi's default MemoryStorage). Per-process,
# not shared across replicas - each instance enforces this limit independently,
# so a caller spread across N replicas effectively gets up to N times the
# limit. Accepted for now: closing the "no rate limiting at all" gap matters
# more than making it airtight against a multi-replica deployment, which this
# app doesn't run as by default. A shared store (e.g. Redis) would remove that
# gap if/when multi-replica auth abuse becomes a real threat model - see
# docs/DECISIONS.md.
limiter = Limiter(key_func=get_remote_address)
