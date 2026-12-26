from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class TeamCreate(BaseModel):
    """创建战队时的请求体校验模型。"""

    name: str = Field(..., min_length=1, max_length=100, description="战队全称，如 Natus Vincere")
    short_name: str | None = Field(default=None, max_length=20, description="战队简称，如 NaVi")
    logo_url: str | None = Field(default=None, max_length=255, description="队标链接")
    external_id: str | None = Field(default=None, max_length=64, description="外部数据源战队ID")


class TeamUpdate(BaseModel):
    """更新战队时的请求体校验模型（支持局部更新，所有字段均选填）。"""

    name: str | None = Field(default=None, min_length=1, max_length=100, description="战队全称")
    short_name: str | None = Field(default=None, max_length=20, description="战队简称")
    logo_url: str | None = Field(default=None, max_length=255, description="队标链接")
    external_id: str | None = Field(default=None, max_length=64, description="外部数据源战队ID")


class TeamOut(BaseModel):
    """接口返回给前端的战队数据模型。"""

    id: int
    name: str
    short_name: str | None = None
    logo_url: str | None = None
    external_id: str | None = None
    created_at: datetime
    updated_at: datetime

    # 允许 Pydantic 直接从 SQLAlchemy ORM 对象属性读取字段
    model_config = ConfigDict(from_attributes=True)
