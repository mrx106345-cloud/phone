"""Optional Redis job wake-up queue with SQLite fallback.

SQLite remains the source of truth. When `QUEUE_BACKEND=redis|auto` and Redis is
reachable, `create_job()` pushes the new id to a Redis list and the engine pops
ids from it first. If Redis is down/misconfigured, everything falls back to the
existing SQLite polling loop - no job is lost.

This is a latency/priority aid, not a replacement for the SQLite queue: bulk
inserts and scheduled jobs are still discovered by `get_pending_jobs()`.
"""
import os
import logging
import threading

logger = logging.getLogger("phonebot.queue")

QUEUE_BACKEND = (os.getenv("QUEUE_BACKEND", "polling") or "polling").lower()
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")
REDIS_PREFIX = os.getenv("REDIS_PREFIX", "phonebot")
LIST_KEY = f"{REDIS_PREFIX}:jobs:pending"

_lock = threading.Lock()
_client = None
_checked = False
_available = False


def _connect():
    global _client, _checked, _available
    if _checked:
        return _client if _available else None
    with _lock:
        if _checked:
            return _client if _available else None
        _checked = True
        if QUEUE_BACKEND not in ("redis", "auto"):
            _available = False
            return None
        try:
            import redis  # redis-py is optional at runtime
            c = redis.from_url(
                REDIS_URL,
                decode_responses=True,
                socket_connect_timeout=0.5,
                socket_timeout=0.5,
            )
            c.ping()
            _client = c
            _available = True
            logger.info(f"Redis queue enabled: {REDIS_URL} ({LIST_KEY})")
        except Exception as e:
            _available = False
            logger.warning(f"Redis queue unavailable, using SQLite polling: {e}")
    return _client if _available else None


def enabled() -> bool:
    return _connect() is not None


def push(job_id: int) -> bool:
    c = _connect()
    if c is None:
        return False
    try:
        c.rpush(LIST_KEY, int(job_id))
        return True
    except Exception as e:
        logger.warning(f"Redis push failed (SQLite still has the job): {e}")
        return False


def pop_batch(limit: int = 100):
    """Pop up to `limit` ids. Returns [] when Redis is disabled/unavailable."""
    c = _connect()
    if c is None:
        return []
    try:
        n = max(1, int(limit))
        if hasattr(c, "lpop"):
            try:
                vals = c.lpop(LIST_KEY, n)
            except TypeError:  # very old redis-py
                vals = [c.lpop(LIST_KEY) for _ in range(n)]
        else:
            vals = []
        if vals is None:
            return []
        if isinstance(vals, (str, bytes, int)):
            vals = [vals]
        out = []
        for v in vals:
            try:
                out.append(int(v))
            except (TypeError, ValueError):
                continue
        return out
    except Exception as e:
        logger.warning(f"Redis pop failed, falling back to SQLite: {e}")
        return []


def status() -> dict:
    return {
        "backend": QUEUE_BACKEND,
        "redis_url_set": bool(REDIS_URL),
        "redis_available": bool(enabled()),
        "list_key": LIST_KEY,
    }
