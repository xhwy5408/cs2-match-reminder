from collections import Counter
from urllib import request as urllib_request

from locust import FastHttpUser, between, events, task

_cache_stats: Counter[str] = Counter()


@events.test_start.add_listener
def on_test_start(environment, **_kwargs):
    """压测启动前先触发一次赛程同步，确保数据库中有稳定的测试数据。"""
    _cache_stats.clear()
    host = (environment.host or "").rstrip("/")
    if not host:
        return
    req = urllib_request.Request(f"{host}/matches/sync", method="POST")
    try:
        with urllib_request.urlopen(req, timeout=5) as resp:
            print(f"[Locust 预热] POST /matches/sync -> HTTP {resp.status}", flush=True)
    except Exception as exc:
        print(f"[Locust 预热警告] 赛程同步失败: {exc}", flush=True)


@events.quitting.add_listener
def on_quitting(_environment, **_kwargs):
    """压测结束时打印 X-Cache 命中统计，便于确认 A/B 对照组配置正确。"""
    total = sum(_cache_stats.values())
    if total == 0:
        return
    hits = _cache_stats.get("HIT", 0)
    misses = _cache_stats.get("MISS", 0)
    bypasses = _cache_stats.get("BYPASS", 0)
    hit_rate = (hits / total) * 100
    print(
        f"\n[X-Cache 统计] total={total} | HIT={hits} | MISS={misses} | "
        f"BYPASS={bypasses} | 命中率={hit_rate:.2f}%\n",
        flush=True,
    )


class CS2ReadUser(FastHttpUser):
    """模拟高频浏览 CS2 赛程与战队的真实读流量（70% 赛程 + 30% 战队）。"""

    wait_time = between(0.02, 0.05)

    @task(7)
    def list_upcoming_matches(self):
        with self.client.get(
            "/matches?status=upcoming&limit=20",
            name="GET /matches?status=upcoming",
            catch_response=True,
        ) as resp:
            if resp.status_code != 200:
                resp.failure(f"unexpected status {resp.status_code}")
                return
            _cache_stats[resp.headers.get("X-Cache", "UNKNOWN")] += 1
            resp.success()

    @task(3)
    def list_teams(self):
        with self.client.get(
            "/teams?limit=20",
            name="GET /teams",
            catch_response=True,
        ) as resp:
            if resp.status_code != 200:
                resp.failure(f"unexpected status {resp.status_code}")
                return
            _cache_stats[resp.headers.get("X-Cache", "UNKNOWN")] += 1
            resp.success()
