import os

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, is_admin_user
from app.core.rate_limit import enforce_rate_limit, get_client_ip
from app.core.security import (
    create_access_token,
    hash_password,
    verify_password_constant_time,
)
from app.database import get_db
from app.models.user import User
from app.schemas.user import TokenOut, UserOut, UserRegister

router = APIRouter(prefix="/auth", tags=["Auth"])


def _to_user_out(user: User) -> UserOut:
    return UserOut.model_validate(user).model_copy(
        update={"is_admin": is_admin_user(user)}
    )


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED, summary="用户注册")
def register(
    request: Request,
    payload: UserRegister,
    db: Session = Depends(get_db),
):
    enforce_rate_limit(
        "register:ip",
        get_client_ip(request),
        limit=int(os.getenv("REGISTER_RATE_LIMIT_PER_MIN", "5")),
        window_seconds=60,
    )
    user = User(
        username=payload.username.strip(),
        email=str(payload.email).lower(),
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="用户名或邮箱已被注册",
        )
    db.refresh(user)
    return _to_user_out(user)


@router.post("/login", response_model=TokenOut, summary="用户登录（获取 JWT Token）")
def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    login_limit = int(os.getenv("LOGIN_RATE_LIMIT_PER_MIN", "10"))
    login_id = form_data.username.strip()
    enforce_rate_limit("login:ip", get_client_ip(request), limit=login_limit, window_seconds=60)
    enforce_rate_limit("login:acct", login_id.lower(), limit=login_limit, window_seconds=60)

    # 兼容使用“用户名”或“邮箱”登录（邮箱不区分大小写）
    stmt = select(User).where(
        or_(User.username == login_id, User.email == login_id.lower())
    )
    user = db.scalar(stmt)

    # 即使账号不存在也执行一次 bcrypt 校验，消除计时侧信道枚举
    password_ok = verify_password_constant_time(
        form_data.password,
        user.password_hash if user is not None else None,
    )
    if user is None or not password_ok:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户名或密码错误",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="该账号已被禁用",
        )

    token = create_access_token(user.id)
    return TokenOut(access_token=token, token_type="bearer")


@router.get("/me", response_model=UserOut, summary="获取当前登录用户信息")
def read_me(current_user: User = Depends(get_current_user)):
    return _to_user_out(current_user)
