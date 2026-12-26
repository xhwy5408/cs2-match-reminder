from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.deps import get_current_user
from app.core.security import create_access_token, hash_password, verify_password
from app.database import get_db
from app.models.user import User
from app.schemas.user import TokenOut, UserOut, UserRegister

router = APIRouter(prefix="/auth", tags=["Auth"])


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED, summary="用户注册")
def register(payload: UserRegister, db: Session = Depends(get_db)):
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
    return user


@router.post("/login", response_model=TokenOut, summary="用户登录（获取 JWT Token）")
def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    # 兼容使用“用户名”或“邮箱”登录（邮箱不区分大小写）
    login_id = form_data.username.strip()
    stmt = select(User).where(
        or_(User.username == login_id, User.email == login_id.lower())
    )
    user = db.scalar(stmt)

    if user is None or not verify_password(form_data.password, user.password_hash):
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
    return current_user
