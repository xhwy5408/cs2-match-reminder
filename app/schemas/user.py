from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserRegister(BaseModel):
    """用户注册请求体。"""

    username: str = Field(..., min_length=2, max_length=50, description="用户名")
    email: EmailStr = Field(..., description="邮箱（用于登录和接收提醒）")
    password: str = Field(..., min_length=6, max_length=72, description="登录密码（6~72位）")


class UserOut(BaseModel):
    """用户信息响应体（严禁包含 password_hash）。"""

    id: int
    username: str
    email: EmailStr
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TokenOut(BaseModel):
    """登录成功返回的 JWT Token 响应体（符合 OAuth2 Bearer 规范）。"""

    access_token: str
    token_type: str = "bearer"
