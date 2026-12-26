import os
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.redis_client import RedisDistributedLock
from app.models.match import Match
from app.models.reminder_log import ReminderLog
from app.models.subscription import Subscription
from app.models.user import User
from app.services.email_sender import send_email

load_dotenv()

BEIJING_TZ = timezone(timedelta(hours=8))


def _build_reminder_email(
    username: str,
    tournament_name: str,
    team_a_name: str,
    team_b_name: str,
    bo_format: int,
    start_time_utc: datetime,
    remind_before_minutes: int,
) -> tuple[str, str]:
    """构造 CS2 开赛提醒邮件的主题与正文（附带北京时间便于用户阅读）。"""
    start_bj = start_time_utc.replace(tzinfo=timezone.utc).astimezone(BEIJING_TZ)
    subject = f"[CS2开赛提醒] {team_a_name} vs {team_b_name} 即将开赛！"
    body = (
        f"你好 {username}：\n\n"
        f"你订阅的战队即将在 {remind_before_minutes} 分钟内开赛，别错过精彩对决！\n\n"
        f"赛事名称：{tournament_name}\n"
        f"对阵双方：{team_a_name} vs {team_b_name} (BO{bo_format})\n"
        f"开赛时间：{start_bj.strftime('%Y-%m-%d %H:%M')} (北京时间)\n"
        f"UTC 时间：{start_time_utc.strftime('%Y-%m-%d %H:%M')} UTC\n\n"
        f"—— CS2 赛事订阅与提醒系统"
    )
    return subject, body


def dispatch_upcoming_reminders(
    db: Session,
    remind_before_minutes: int | None = None,
) -> dict[str, int | bool]:
    """
    扫描未来 remind_before_minutes 分钟内即将开赛的比赛并发送提醒：
    0. 入口抢占 Redis 分布式锁（SET NX EX），防止多实例并发重复扫描
    1. 走联合索引 (status, start_time) 查出窗口内的未开赛比赛
    2. 查出订阅了任意一方战队的活跃用户并去重（避免同时订阅双方收到两封）
    3. 先插入 reminder_logs(pending) 占坑，靠数据库唯一约束 uk_user_match_window 保证幂等防重
    4. 发信成功后标为 sent，失败记录 error_message 并标为 failed（单条失败不影响其他用户）
    """
    window = remind_before_minutes or int(os.getenv("REMIND_BEFORE_MINUTES", "30"))
    lock_key = f"lock:reminder:dispatch:{window}"

    with RedisDistributedLock(lock_key, ttl_seconds=45) as lock:
        if not lock.acquired:
            return {
                "window_minutes": window,
                "matches_scanned": 0,
                "sent": 0,
                "skipped_duplicate": 0,
                "failed": 0,
                "locked_skipped": True,
            }

        now_utc = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
        deadline_utc = now_utc + timedelta(minutes=window)

        matches = list(
            db.scalars(
                select(Match)
                .options(joinedload(Match.team_a), joinedload(Match.team_b))
                .where(
                    Match.status == "upcoming",
                    Match.start_time >= now_utc,
                    Match.start_time <= deadline_utc,
                )
                .order_by(Match.start_time.asc())
            ).all()
        )

        # 先提取只读快照，避免循环内 commit / rollback 导致 ORM 对象过期重查
        match_snapshots = [
            (
                m.id,
                m.tournament_name,
                m.team_a_id,
                m.team_b_id,
                m.team_a.short_name or m.team_a.name,
                m.team_b.short_name or m.team_b.name,
                m.bo_format,
                m.start_time,
            )
            for m in matches
        ]

        sent = 0
        skipped_duplicate = 0
        failed = 0

        for (
            match_id,
            tournament_name,
            team_a_id,
            team_b_id,
            team_a_name,
            team_b_name,
            bo_format,
            start_time_utc,
        ) in match_snapshots:
            users = list(
                db.scalars(
                    select(User)
                    .join(Subscription, Subscription.user_id == User.id)
                    .where(
                        User.is_active.is_(True),
                        Subscription.team_id.in_([team_a_id, team_b_id]),
                    )
                    .distinct()
                ).all()
            )
            user_snapshots = [(u.id, u.username, u.email) for u in users]

            for user_id, username, user_email in user_snapshots:
                # 1) 先占坑：靠联合唯一约束 (user_id, match_id, remind_before_minutes) 防止并发重复发送
                log = ReminderLog(
                    user_id=user_id,
                    match_id=match_id,
                    remind_before_minutes=window,
                    status="pending",
                )
                db.add(log)
                try:
                    db.commit()
                except IntegrityError:
                    db.rollback()
                    skipped_duplicate += 1
                    continue

                # 2) 发信并更新最终状态
                subject, body = _build_reminder_email(
                    username=username,
                    tournament_name=tournament_name,
                    team_a_name=team_a_name,
                    team_b_name=team_b_name,
                    bo_format=bo_format,
                    start_time_utc=start_time_utc,
                    remind_before_minutes=window,
                )
                try:
                    send_email(user_email, subject, body)
                    log.status = "sent"
                    log.sent_at = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
                    log.error_message = None
                    db.commit()
                    sent += 1
                except Exception as exc:
                    db.rollback()
                    # 重新获取已提交的 pending 记录并标记为 failed
                    failed_log = db.get(ReminderLog, log.id)
                    if failed_log is not None:
                        failed_log.status = "failed"
                        failed_log.error_message = str(exc)[:500]
                        db.commit()
                    failed += 1

        return {
            "window_minutes": window,
            "matches_scanned": len(match_snapshots),
            "sent": sent,
            "skipped_duplicate": skipped_duplicate,
            "failed": failed,
            "locked_skipped": False,
        }
