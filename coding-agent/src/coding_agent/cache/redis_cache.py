import json
import logging
import random
import secrets
import threading
import time

from redis.exceptions import RedisError

logger = logging.getLogger('uvicorn.error')


class CacheBusy(Exception):
    """The cache refresh or fallback is temporarily busy."""


# These scripts make checking lock ownership and changing Redis one operation.
SAVE_IF_OWNER = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
    redis.call('SET', KEYS[2], ARGV[2], 'EX', ARGV[3])
    return 1
end
return 0
"""
RELEASE_IF_OWNER = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
    return redis.call('DEL', KEYS[1])
end
return 0
"""


class ChallengeCache:
    def __init__(self, client, wait_seconds=2):
        self.client = client
        self.wait_seconds = wait_seconds
        # ponytail: this limit is per process; use shared protection when scaling.
        self.fallback_slots = threading.BoundedSemaphore(4)

    def close(self):
        self.client.close()

    def read(self, key):
        value = self.client.get(key)
        if value is None:
            return None
        try:
            return json.loads(value)
        except (ValueError, TypeError):
            return None

    def fallback(self, loader):
        # Bound source reads during a Redis outage instead of flooding PostgreSQL.
        if not self.fallback_slots.acquire(blocking=False):
            raise CacheBusy('Challenge service is busy. Please try again.')
        try:
            return loader()
        finally:
            self.fallback_slots.release()

    def get_or_load(self, name, loader):
        key = 'mindloom:cache:v1:' + name
        lock_key = 'mindloom:lock:v1:' + name
        owner = secrets.token_hex(16)
        try:
            value = self.read(key)
            if value is not None:
                logger.info('Redis cache HIT: %s', key)
                return value
            logger.info('Redis cache MISS: %s', key)
            locked = self.client.set(lock_key, owner, nx=True, px=10000)
        except RedisError:
            logger.warning('Redis unavailable; reading source: %s', key)
            return self.fallback(loader)

        if not locked:
            deadline = time.monotonic() + self.wait_seconds
            while time.monotonic() < deadline:
                time.sleep(0.05)
                try:
                    value = self.read(key)
                except RedisError:
                    logger.warning('Redis unavailable; reading source: %s', key)
                    return self.fallback(loader)
                if value is not None:
                    logger.info('Redis cache HIT after waiting: %s', key)
                    return value
            raise CacheBusy('Challenge is loading. Please try again.')

        try:
            try:
                value = self.read(key)
            except RedisError:
                logger.warning('Redis unavailable; reading source: %s', key)
                return self.fallback(loader)
            if value is not None:
                logger.info('Redis cache HIT after locking: %s', key)
                return value

            value = loader()
            # Save only while we still own the lock; add jitter to spread expiry.
            try:
                ttl = 300 + random.randint(0, 60)
                saved = self.client.eval(SAVE_IF_OWNER, 2, lock_key, key, owner,
                                         json.dumps(value), ttl)
                if saved:
                    logger.info('Redis cache SAVED: %s (TTL: %s seconds)', key, ttl)
                else:
                    logger.warning('Redis cache not saved; lock expired: %s', key)
            except RedisError:
                logger.warning('Redis cache save failed: %s', key)
            return value
        finally:
            try:
                self.client.eval(RELEASE_IF_OWNER, 1, lock_key, owner)
            except RedisError:
                pass  # The lock has its own expiry.
