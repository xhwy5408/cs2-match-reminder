import logging
import os
from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler
from dotenv import load_dotenv

from app.core.redis_client import RedisDistributedLock
from app.database import SessionLocal
from app.services.match_sync import sync_mock_matches
from app.services.reminder_service import dispatch_upcoming_reminders

load_dotenv()

logger = logging.getLogger("cs2_reminder.scheduler")
if not logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(
        logging.Formatter("[%(asctime)s] [%(levelname)s] %(name)s - %(message)s")
    )
    logger.addHandler(_handler)
logger.setLevel(logging.INFO)
logger.propagate = False

_scheduler: BackgroundScheduler | None = None


def _is_scheduler_enabled() -> bool:
    return os.getenv("SCHEDULER_ENABLED", "true").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def run_sync_matches_job() -> None:
    """后台定时任务：同步赛程（分布式锁防多实例重入 + 独立开关 Session）。"""
    with RedisDistributedLock("lock:matches:sync", ttl_seconds=60) as lock:
        if not lock.acquired:
            logger.info("已有其他实例正在执行赛程同步，已跳过本次触发")
            return
        db = SessionLocal()
        try:
            result = sync_mock_matches(db)
            logger.info("定时赛程同步完成: %s", result)
        except Exception:
            logger.exception("定时赛程同步失败")
        finally:
            db.close()


def run_dispatch_reminders_job() -> None:
    """后台定时任务：扫描即将开赛的比赛并发送提醒。"""
    db = SessionLocal()
    try:
        result = dispatch_upcoming_reminders(db)
        logger.info("定时提醒扫描完成: %s", result)
    except Exception:
        logger.exception("定时提醒扫描失败")
    finally:
        db.close()


def start_scheduler() -> None:
    """随 FastAPI 启动拉起后台定时调度器。"""
    global _scheduler

    if not _is_scheduler_enabled():
        logger.info("SCHEDULER_ENABLED=false，已跳过启动内置定时调度器")
        return

    if _scheduler is not None and _scheduler.running:
        return

    sync_minutes = int(os.getenv("MATCH_SYNC_INTERVAL_MINUTES", "10"))
    scan_seconds = int(os.getenv("REMINDER_SCAN_INTERVAL_SECONDS", "60"))

    scheduler = BackgroundScheduler(timezone="UTC")
    scheduler.add_job(
        run_sync_matches_job,
        trigger="interval",
        minutes=sync_minutes,
        id="sync_matches_job",
        name="同步 CS2 赛程",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        run_dispatch_reminders_job,
        trigger="interval",
        seconds=scan_seconds,
        id="dispatch_reminders_job",
        name="扫描并发送开赛提醒",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    _scheduler = scheduler
    logger.info(
        "定时调度器已启动（赛程同步间隔=%d分钟，提醒扫描间隔=%d秒）",
        sync_minutes,
        scan_seconds,
    )


def stop_scheduler() -> None:
    """随 FastAPI 关闭优雅停止后台定时调度器。"""
    global _scheduler

    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("定时调度器已停止")
    _scheduler = None


def get_scheduler_status() -> dict[str, Any]:
    """返回当前调度器运行状态及各任务的下次触发时间（UTC）。"""
    running = _scheduler is not None and _scheduler.running
    jobs: list[dict[str, Any]] = []
    if running and _scheduler is not None:
        for job in _scheduler.get_jobs():
            jobs.append(
                {
                    "id": job.id,
                    "name": job.name,
                    "next_run_time_utc": (
                        job.next_run_time.isoformat() if job.next_run_time else None
                    ),
                }
            )
    return {
        "enabled": _is_scheduler_enabled(),
        "running": running,
        "jobs": jobs,
    }
