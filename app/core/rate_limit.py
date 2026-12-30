import logging
import math
import os
import threading
import time

import redis
from fastapi import HTTPException, Request, status

from app.core.redis_client import get_redis_client

logger = logging.getLogger("cs2_reminder.ratelimit")

_RATE_LIMIT_LUA = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then
    redis.call('EXPIRE', KEYS[1], ARGV[1])
end
local ttl = redis.call('TTL', KEYS[1])
return {count, ttl}
"""

_mem_lock = threading.Lock()
_mem_buckets: dict[str, tuple[int, float]] = {}


def _is_truthy(raw: str | None) -> bool:
    return (raw or "").strip().lower() in {"1", "true", "yes", "on"}


def get_client_ip(request: Request) -> str:
    """获取客户端 IP；仅在显式开启 TRUST_PROXY_HEADERS 时读取反代请求头。"""
    if _is_truthy(os.getenv("TRUST_PROXY_HEADERS", "false")):
        real_ip = (request.headers.get("x-real-ip") or "").strip()
        if real_ip:
            return real_ip
        forwarded = (request.headers.get("x-forwarded-for") or "").strip()
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _reset_memory_limiter() -> None:
    """仅用于单元测试清理内存限流计数。"""
    with _mem_lock:
        _mem_buckets.clear()


def _check_memory_limit(key: str, limit: int, window_seconds: int) -> tuple[int, int]:
    now = time.monotonic()
    with _mem_lock:
        entry = _mem_buckets.get(key)
        if entry is None or now >= entry[1]:
            expires_at = now + window_seconds
            _mem_buckets[key] = (1, expires_at)
            return 1, window_seconds

        count, expires_at = entry
        count += 1
        _mem_buckets[key] = (count, expires_at)
        retry_after = max(1, math.ceil(expires_at - now))

        # 简单清理已过期键，避免内存无限增长
        if len(_mem_buckets) > 4096:
            expired = [k for k, (_, exp) in _mem_buckets.items() if now >= exp]
            for k in expired:
                _mem_buckets.pop(k, None)

        return count, retry_after


def enforce_rate_limit(
    scope: str,
    identifier: str,
    limit: int,
    window_seconds: int = 60,
) -> None:
    """
    固定窗口频控（优先使用 Redis Lua 原子计数；Redis 禁用或故障时降级为进程内限流）。
    超限时抛出 HTTP 429 Too Many Requests 并附带 Retry-After 响应头。
    """
    if limit <= 0:
        return

    norm_id = (identifier or "unknown").strip().lower()[:128]
    key = f"rl:{scope}:{norm_id}"

    client = get_redis_client()
    count: int
    retry_after: int

    if client is not None:
        try:
            result = client.eval(_RATE_LIMIT_LUA, 1, key, window_seconds)
            count = int(result[0])
            ttl = int(result[1])
            retry_after = ttl if ttl > 0 else window_seconds
        except (redis.RedisError, ValueError, TypeError, IndexError) as exc:
            logger.warning("Redis 限流异常，已降级为进程内限流: %s", exc)
            count, retry_after = _check_memory_limit(key, limit, window_seconds)
    else:
        count, retry_after = _check_memory_limit(key, limit, window_seconds)

    if count > limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="请求过于频繁，请稍后再试",
            headers={"Retry-After": str(retry_after)},
        )
