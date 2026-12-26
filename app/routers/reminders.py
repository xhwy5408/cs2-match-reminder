from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.deps import get_current_user
from app.database import get_db
from app.models.match import Match
from app.models.reminder_log import ReminderLog
from app.models.user import User
from app.schemas.reminder import ReminderLogOut, ReminderRunResult
from app.services.reminder_service import dispatch_upcoming_reminders

router = APIRouter(prefix="/reminders", tags=["Reminders"])


@router.post("/run", response_model=ReminderRunResult, summary="手动触发一次开赛提醒扫描")
def trigger_reminders(
    remind_before_minutes: int | None = Query(
        default=None, ge=1, le=1440, description="提前提醒窗口（分钟），不传则读取 .env 默认值 30"
    ),
    db: Session = Depends(get_db),
):
    return dispatch_upcoming_reminders(db, remind_before_minutes=remind_before_minutes)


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
