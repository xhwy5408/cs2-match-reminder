from datetime import datetime
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _clean_no_control_chars(value: str | None, *, field_label: str, required: bool) -> str | None:
    if value is None:
        return None
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValueError(f"{field_label}不能包含换行符或控制字符")
    cleaned = value.strip()
    if not cleaned:
        if required:
            raise ValueError(f"{field_label}不能为空或纯空格")
        return None
    return cleaned


def _validate_logo_url(value: str | None) -> str | None:
    if value is None:
        return None
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValueError("队标链接不能包含控制字符")
    cleaned = value.strip()
    if not cleaned:
        return None
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError("队标链接仅支持 http 或 https 协议的完整 URL")
    return cleaned


class TeamCreate(BaseModel):
    """创建战队时的请求体校验模型。"""

    name: str = Field(..., min_length=1, max_length=100, description="战队全称，如 Natus Vincere")
    short_name: str | None = Field(default=None, max_length=20, description="战队简称，如 NaVi")
    logo_url: str | None = Field(default=None, max_length=255, description="队标链接（仅 http/https）")
    external_id: str | None = Field(default=None, max_length=64, description="外部数据源战队ID")

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        return _clean_no_control_chars(v, field_label="战队名称", required=True)  # type: ignore[return-value]

    @field_validator("short_name")
    @classmethod
    def validate_short_name(cls, v: str | None) -> str | None:
        return _clean_no_control_chars(v, field_label="战队简称", required=False)

    @field_validator("logo_url")
    @classmethod
    def validate_logo_url(cls, v: str | None) -> str | None:
        return _validate_logo_url(v)

    @field_validator("external_id")
    @classmethod
    def normalize_external_id(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None


class TeamUpdate(BaseModel):
    """更新战队时的请求体校验模型（支持局部更新，所有字段均选填）。"""

    name: str | None = Field(default=None, min_length=1, max_length=100, description="战队全称")
    short_name: str | None = Field(default=None, max_length=20, description="战队简称")
    logo_url: str | None = Field(default=None, max_length=255, description="队标链接（仅 http/https）")
    external_id: str | None = Field(default=None, max_length=64, description="外部数据源战队ID")

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _clean_no_control_chars(v, field_label="战队名称", required=True)

    @field_validator("short_name")
    @classmethod
    def validate_short_name(cls, v: str | None) -> str | None:
        return _clean_no_control_chars(v, field_label="战队简称", required=False)

    @field_validator("logo_url")
    @classmethod
    def validate_logo_url(cls, v: str | None) -> str | None:
        return _validate_logo_url(v)

    @field_validator("external_id")
    @classmethod
    def normalize_external_id(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None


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
