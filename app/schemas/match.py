from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.schemas.team import TeamOut


class MatchOut(BaseModel):
    """赛程响应体（start_time 为 UTC 时间），嵌套双方战队详情。"""

    id: int
    external_id: str | None = None
    tournament_name: str
    team_a_id: int
    team_b_id: int
    start_time: datetime
    status: str
    bo_format: int
    created_at: datetime
    updated_at: datetime
    team_a: TeamOut
    team_b: TeamOut

    model_config = ConfigDict(from_attributes=True)


class MatchSyncResult(BaseModel):
    """赛程同步执行结果。"""

    source: str = "mock"
    total_fetched: int
    created: int
    updated: int
    teams_created: int
    skipped: int = 0
