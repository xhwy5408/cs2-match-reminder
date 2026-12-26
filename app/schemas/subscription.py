from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.team import TeamOut


class SubscriptionCreate(BaseModel):
    """订阅战队请求体（只传 team_id，user_id 由后端从当前登录态获取）。"""

    team_id: int = Field(..., gt=0, description="要订阅的战队ID")


class SubscriptionOut(BaseModel):
    """订阅记录响应体，嵌套返回战队详情。"""

    id: int
    team_id: int
    created_at: datetime
    team: TeamOut

    model_config = ConfigDict(from_attributes=True)
