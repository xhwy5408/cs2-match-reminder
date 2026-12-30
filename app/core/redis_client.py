import json
import logging
import os
import random
import uuid
from typing import Any

import redis
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("cs2_reminder.redis")

_client: redis.Redis | None = None
_client_url: str | None = None


def is_redis_enabled() -> bool:
    return os.getenv("REDIS_ENABLED", "true").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def get_cache_ttl() -> int:
    return max(5, int(os.getenv("CACHE_TTL_SECONDS", "60")))


def get_redis_client() -> redis.Redis | None:
    """获取复用连接池的 Redis 客户端；禁用或未配置时返回 None。"""
    global _client, _client_url

    if not is_redis_enabled():
        return None

    url = os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0").strip()
    if not url:
        return None

    if _client is None or _client_url != url:
        _client = redis.Redis.from_url(
            url,
            decode_responses=True,
            socket_connect_timeout=1.0,
            socket_timeout=1.0,
            max_connections=50,
        )
        _client_url = url
    return _client


def get_cache_version(namespace: str) -> int | None:
    """读取命名空间版本号（O(1)），Redis 不可用时返回 None 触发降级。"""
    client = get_redis_client()
    if client is None:
        return None
    try:
        raw = client.get(f"cache:ver:{namespace}")
        return int(raw) if raw is not None else 1
    except (redis.RedisError, ValueError) as exc:
        logger.warning("Redis 读取版本号失败，已降级直查 MySQL: %s", exc)
        return None


def bump_cache_version(namespace: str) -> None:
    """写操作后原子递增命名空间版本号（O(1)），让该模块旧缓存立刻逻辑失效。"""
    client = get_redis_client()
    if client is None:
        return
    try:
        client.incr(f"cache:ver:{namespace}")
    except redis.RedisError as exc:
        logger.warning("Redis 失效版本号失败（忽略）: %s", exc)


def cache_get_json(key: str) -> tuple[Any | None, bool]:
    """
    读取缓存并反序列化 JSON。
    返回 (value, redis_ok)：redis_ok=False 表示 Redis 禁用或异常，已降级。
    """
    client = get_redis_client()
    if client is None:
        return None, False
    try:
        raw = client.get(key)
        if raw is None:
            return None, True
        return json.loads(raw), True
    except (redis.RedisError, json.JSONDecodeError) as exc:
        logger.warning("Redis 读取缓存失败，已降级直查 MySQL: %s", exc)
        return None, False


def cache_set_json(key: str, data: Any, base_ttl: int | None = None) -> bool:
    """写入 JSON 缓存，并叠加随机抖动 TTL（防缓存雪崩）。"""
    client = get_redis_client()
    if client is None:
        return False
    ttl = base_ttl if base_ttl is not None else get_cache_ttl()
    jitter = random.randint(0, max(1, ttl // 4))
    try:
        payload = json.dumps(data, ensure_ascii=False)
        client.setex(key, ttl + jitter, payload)
        return True
    except (redis.RedisError, TypeError) as exc:
        logger.warning("Redis 写入缓存失败（忽略）: %s", exc)
        return False


def get_redis_status() -> dict[str, Any]:
    """健康检查用：返回 Redis 是否启用与实时连通状态。"""
    enabled = is_redis_enabled()
    if not enabled:
        return {"enabled": False, "connected": False, "detail": "REDIS_ENABLED=false"}
    client = get_redis_client()
    if client is None:
        return {"enabled": True, "connected": False, "detail": "未配置 REDIS_URL"}
    try:
        client.ping()
        return {"enabled": True, "connected": True, "detail": "pong"}
    except redis.RedisError as exc:
        logger.warning("Redis 健康检查失败: %s", exc)
        return {"enabled": True, "connected": False, "detail": "unavailable"}


_UNLOCK_LUA = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('del', KEYS[1])
else
    return 0
end
"""


class RedisDistributedLock:
    """
    基于 Redis 的分布式锁（SET NX EX + Lua 原子安全解锁）：
    - 获取成功：acquired = True
    - 已被其他实例持有：acquired = False
    - Redis 禁用或异常：优雅降级为 acquired = True（由数据库唯一约束做最终强一致兜底）
    """

    def __init__(self, key: str, ttl_seconds: int = 45):
        self.key = key
        self.ttl_seconds = max(1, ttl_seconds)
        self.token = uuid.uuid4().hex
        self.acquired = False
        self._held_in_redis = False

    def __enter__(self) -> "RedisDistributedLock":
        client = get_redis_client()
        if client is None:
            self.acquired = True
            return self
        try:
            ok = client.set(self.key, self.token, nx=True, ex=self.ttl_seconds)
            self.acquired = bool(ok)
            self._held_in_redis = self.acquired
        except redis.RedisError as exc:
            logger.warning("Redis 分布式锁加锁失败，已降级由数据库唯一约束兜底: %s", exc)
            self.acquired = True
            self._held_in_redis = False
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if not self._held_in_redis:
            return
        client = get_redis_client()
        if client is None:
            return
        try:
            client.eval(_UNLOCK_LUA, 1, self.key, self.token)
        except redis.RedisError as exc:
            logger.warning("Redis 分布式锁释放失败（将随 TTL 自动过期）: %s", exc)
        finally:
            self._held_in_redis = False
