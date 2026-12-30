from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.schemas.match import MatchOut


class ReminderLogOut(BaseModel):
    """提醒记录响应体，嵌套比赛及双方战队信息。"""

    id: int
    user_id: int
    match_id: int
    remind_before_minutes: int
    status: str
    error_message: str | None = None
    sent_at: datetime | None = None
    created_at: datetime
    match: MatchOut

    model_config = ConfigDict(from_attributes=True)


class ReminderRunResult(BaseModel):
    """一次提醒扫描任务的执行统计。"""

    window_minutes: int
    matches_scanned: int
    sent: int
    skipped_duplicate: int
    failed: int
    locked_skipped: bool = False


class ReminderTriggerOut(BaseModel):
    """异步触发提醒扫描任务的响应体。"""

    status: str = "accepted"
    message: str
