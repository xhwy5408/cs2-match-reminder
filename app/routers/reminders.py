from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.deps import get_current_user, require_admin
from app.core.scheduler import run_dispatch_reminders_job
from app.database import get_db
from app.models.match import Match
from app.models.reminder_log import ReminderLog
from app.models.user import User
from app.schemas.reminder import ReminderLogOut, ReminderTriggerOut

router = APIRouter(prefix="/reminders", tags=["Reminders"])


@router.post(
    "/run",
    response_model=ReminderTriggerOut,
    status_code=status.HTTP_202_ACCEPTED,
    summary="手动触发一次开赛提醒扫描（仅管理员，后台异步执行）",
)
def trigger_reminders(
    background_tasks: BackgroundTasks,
    _admin: User = Depends(require_admin),
):
    # 放入后台任务异步执行，避免逐封 SMTP 发信阻塞线程池；提醒窗口严格由服务端 .env 控制
    background_tasks.add_task(run_dispatch_reminders_job)
    return ReminderTriggerOut(
        status="accepted",
        message="提醒扫描任务已在后台启动，请稍后刷新提醒记录查看结果",
    )


@router.get("/logs", response_model=list[ReminderLogOut], summary="查看我的提醒发送记录")
def list_my_reminder_logs(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    stmt = (
        select(ReminderLog)
        .options(
            joinedload(ReminderLog.match).joinedload(Match.team_a),
            joinedload(ReminderLog.match).joinedload(Match.team_b),
        )
        .where(ReminderLog.user_id == current_user.id)
        .order_by(ReminderLog.created_at.desc())
        .offset(skip)
        .limit(limit)
    )
    return list(db.scalars(stmt).all())
