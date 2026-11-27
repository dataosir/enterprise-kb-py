from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING

from app.config import (
    REDIS_CONNECT_TIMEOUT,
    REDIS_RETRY_COOLDOWN_SECONDS,
    REDIS_URL,
)

if TYPE_CHECKING:
    import redis

logger = logging.getLogger(__name__)

_client: redis.Redis | None = None
_available: bool | None = None
_next_retry_at = 0.0
_warned = False
_connect_lock = threading.Lock()


def get_redis() -> redis.Redis | None:
    """返回 Redis 客户端；未配置或不可用时返回 None（冷却期内不重试）。"""
    global _client, _available, _warned

    if not REDIS_URL:
        return None
    if _available is True and _client is not None:
        return _client
    if _available is False and time.monotonic() < _next_retry_at:
        return None

    with _connect_lock:
        if _available is True and _client is not None:
            return _client
        if _available is False and time.monotonic() < _next_retry_at:
            return None

        import redis as redis_lib

        try:
            client = redis_lib.from_url(
                REDIS_URL,
                decode_responses=True,
                socket_connect_timeout=REDIS_CONNECT_TIMEOUT,
                socket_timeout=REDIS_CONNECT_TIMEOUT,
                retry_on_timeout=False,
            )
            client.ping()
        except Exception as exc:
            _mark_unavailable(exc)
            return None

        _client = client
        _available = True
        if _warned:
            logger.info("Redis connection recovered")
            _warned = False
        else:
            logger.info("Redis connected")
        return _client


def mark_redis_unavailable(exc: Exception | None = None) -> None:
    """运行期 Redis 操作失败时调用，触发内存降级并进入重连冷却。"""
    _mark_unavailable(exc)


def _mark_unavailable(exc: Exception | None) -> None:
    global _client, _available, _next_retry_at, _warned

    if _client is not None:
        try:
            _client.close()
        except Exception:
            pass
    _client = None
    _available = False
    _next_retry_at = time.monotonic() + REDIS_RETRY_COOLDOWN_SECONDS

    if _warned:
        logger.debug("Redis still unavailable: %s", exc)
        return
    detail = f": {exc}" if exc is not None else ""
    logger.warning(
        "Redis unavailable%s, falling back to in-memory mode (retry in %ss)",
        detail,
        int(REDIS_RETRY_COOLDOWN_SECONDS),
    )
    _warned = True


def redis_status() -> str:
    """connected | unavailable | not_configured"""
    if not REDIS_URL:
        return "not_configured"
    client = get_redis()
    if client is None:
        return "unavailable"
    try:
        client.ping()
        return "connected"
    except Exception as exc:
        _mark_unavailable(exc)
        return "unavailable"


def reset_redis_client() -> None:
    """测试或重连时重置客户端缓存。"""
    global _client, _available, _next_retry_at, _warned
    if _client is not None:
        try:
            _client.close()
        except Exception:
            pass
    _client = None
    _available = None
    _next_retry_at = 0.0
    _warned = False
