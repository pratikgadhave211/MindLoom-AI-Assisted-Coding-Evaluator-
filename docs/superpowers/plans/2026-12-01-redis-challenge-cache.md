# Redis Challenge Cache Implementation Plan

**Goal:** Cache public challenge catalog and details in Redis without weakening authentication or overwhelming PostgreSQL on a cache miss.

**Architecture:** FastAPI authenticates requests before cache access. A cache-aside helper reads Redis, coordinates refreshes using per-key locks, and loads authoritative challenge data on a miss. Redis is disposable; PostgreSQL and question files remain authoritative.

**Tech stack:** FastAPI, redis-py, Redis 7, PostgreSQL, Docker Compose.

## Files

- `coding-agent/compose.yaml`: local cache-only Redis, loopback port, LRU and health check (already added).
- `coding-agent/pyproject.toml`: add a compatible redis-py dependency.
- `coding-agent/src/coding_agent/cache/__init__.py` and `redis_cache.py`: Redis connection, read/write, jitter, bounded lock coordination and safe fallback.
- `coding-agent/src/coding_agent/api.py`: create and close the client with app lifespan; use the helper for challenge catalog and detail after authentication.
- `coding-agent/src/coding_agent/config.py` or existing environment configuration: Redis URL and reasonable connection timeouts.
- `coding-agent/tests/`: focused tests for cache behavior, authentication and failure modes.
- `coding-agent/README.md`: setup, configuration and invalidation instructions.

## Work

- [ ] Add a reusable Redis client with short connection/read timeouts, close on shutdown, and default local URL `redis://127.0.0.1:16379/0`.
- [ ] Cache only the existing public catalog and question response; use versioned keys `cache:v1:challenges` and `cache:v1:challenge:<id>`. Do not cache hidden tests or reference solutions, and do not cache user-specific data.
- [ ] On hit return cached JSON. On miss acquire a key-specific lock with `SET NX PX` and a unique random owner token, then check the cache again. Winner loads source, stores JSON with TTL 300–360 seconds, and releases the lock only if the owner token matches via atomic compare-and-delete. Never wait indefinitely for a lock.
- [ ] Waiters poll the cached result briefly with a bounded timeout. On timeout return a temporary unavailable error; do not send all waiters to PostgreSQL. Make lock TTL exceed the loader timeout, and do not write after losing ownership. Explicitly test slow loaders.
- [ ] For Redis connection failures, allow only a small bounded number of source reads per app process and fail quickly when saturated. A per-process bound does not coordinate multiple workers or servers; revisit shared protection before scaling. Cache outage must never bypass authentication.
- [ ] Invalidate catalog and detail keys after successful challenge edits or deactivation when such a write path exists. Until then document TTL-bound staleness and invalidate on admin changes/deployment. Do not serve stale disabled/private challenges by design.
- [ ] Test hit, miss, expiry/jitter, simultaneous same-key misses with one loader, lock timeout/crash and token-safe release, Redis outage/fallback saturation, unauthorized users, public-only content, and updates/invalidation. Run a local Redis integration check and existing API tests.

**Scope:** Keep rate-limit state in a separately configured Redis instance when that feature is designed. Do not put rate limits or sessions in this eviction-enabled cache.
