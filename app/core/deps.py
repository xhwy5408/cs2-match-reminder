import os

from dotenv import load_dotenv
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.core.security import decode_access_token
from app.database import get_db
from app.models.user import User

load_dotenv()

# 使用相对路径，兼容根路径和子路径反向代理部署（如 /cs2/）
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="auth/login")


def get_admin_emails() -> set[str]:
    """从 .env 的 ADMIN_EMAILS 读取管理员邮箱集合（逗号分隔，统一小写去空格）。"""
    raw = os.getenv("ADMIN_EMAILS", "")
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


def is_admin_user(user: User) -> bool:
    """判断用户是否属于管理员。"""
    return user.email.lower() in get_admin_emails()


def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    """从请求头解析 Bearer Token 并返回当前登录用户，失败统一返回 401。"""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="登录凭证无效或已过期，请重新登录",
        headers={"WWW-Authenticate": "Bearer"},
    )

    user_id = decode_access_token(token)
    if user_id is None:
        raise credentials_exception

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise credentials_exception

    return user


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    """管理员权限校验依赖：非管理员统一返回 403 Forbidden。"""
    if not is_admin_user(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="需要管理员权限",
        )
    return current_user
