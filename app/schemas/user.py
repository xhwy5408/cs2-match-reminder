from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class UserRegister(BaseModel):
    """用户注册请求体。"""

    username: str = Field(..., min_length=2, max_length=50, description="用户名")
    email: EmailStr = Field(..., description="邮箱（用于登录和接收提醒）")
    password: str = Field(..., min_length=6, max_length=72, description="登录密码（6~72 字节）")

    @field_validator("password")
    @classmethod
    def validate_password_bytes(cls, value: str) -> str:
        # bcrypt 算法上限为 72 UTF-8 字节（汉字占 3 字节，按字符限制会放行导致 500）
        if len(value.encode("utf-8")) > 72:
            raise ValueError("密码 UTF-8 编码长度不能超过 72 字节")
        return value


class UserOut(BaseModel):
    """用户信息响应体（严禁包含 password_hash）。"""

    id: int
    username: str
    email: EmailStr
    is_active: bool
    is_admin: bool = False
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TokenOut(BaseModel):
    """登录成功返回的 JWT Token 响应体（符合 OAuth2 Bearer 规范）。"""

    access_token: str
    token_type: str = "bearer"
