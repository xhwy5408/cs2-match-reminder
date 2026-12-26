import unittest
from unittest.mock import patch

import redis

from app.core.redis_client import RedisDistributedLock


class FakeRedis:
    """内存模拟 Redis：支持 SET NX EX 与 Lua token 比对删除。"""

    def __init__(self):
        self.store: dict[str, str] = {}

    def set(self, key: str, value: str, nx: bool = False, ex: int | None = None):
        if nx and key in self.store:
            return None
        self.store[key] = value
        return True

    def eval(self, _script: str, numkeys: int, key: str, token: str):
        assert numkeys == 1
        if self.store.get(key) == token:
            del self.store[key]
            return 1
        return 0


class BrokenRedis:
    def set(self, *_args, **_kwargs):
        raise redis.ConnectionError("mock redis down")

    def eval(self, *_args, **_kwargs):
        raise redis.ConnectionError("mock redis down")


class TestRedisDistributedLock(unittest.TestCase):
    def test_mutual_exclusion(self):
        fake = FakeRedis()
        with patch("app.core.redis_client.get_redis_client", return_value=fake):
            with RedisDistributedLock("lock:test", ttl_seconds=30) as lock1:
                self.assertTrue(lock1.acquired)
                with RedisDistributedLock("lock:test", ttl_seconds=30) as lock2:
                    self.assertFalse(lock2.acquired)

    def test_release_allows_reacquire(self):
        fake = FakeRedis()
        with patch("app.core.redis_client.get_redis_client", return_value=fake):
            with RedisDistributedLock("lock:test", ttl_seconds=30) as lock1:
                self.assertTrue(lock1.acquired)
            self.assertNotIn("lock:test", fake.store)
            with RedisDistributedLock("lock:test", ttl_seconds=30) as lock2:
                self.assertTrue(lock2.acquired)

    def test_lua_prevents_deleting_other_owners_lock(self):
        fake = FakeRedis()
        with patch("app.core.redis_client.get_redis_client", return_value=fake):
            lock1 = RedisDistributedLock("lock:test", ttl_seconds=1)
            lock1.__enter__()
            self.assertTrue(lock1.acquired)

            # 模拟 lock1 超时后 key 被 lock2 抢占
            fake.store["lock:test"] = "other-owner-token"

            lock1.__exit__(None, None, None)
            self.assertEqual(fake.store.get("lock:test"), "other-owner-token")

    def test_fallback_when_redis_unavailable_or_broken(self):
        with patch("app.core.redis_client.get_redis_client", return_value=None):
            with RedisDistributedLock("lock:test", ttl_seconds=30) as lock:
                self.assertTrue(lock.acquired)

        with patch("app.core.redis_client.get_redis_client", return_value=BrokenRedis()):
            with RedisDistributedLock("lock:test", ttl_seconds=30) as lock:
                self.assertTrue(lock.acquired)


if __name__ == "__main__":
    unittest.main()
