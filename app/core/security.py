import os
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from dotenv import load_dotenv

load_dotenv()

MIN_JWT_SECRET_BYTES = 32
_WEAK_SECRET_SUBSTRINGS = (
    "change-me",
    "change_me",
    "please-change-this",
    "in-production",
    "placeholder",
    "cs2-docker-dev-secret",
    "your-secret",
    "secret-key-here",
)


def validate_jwt_secret(secret: str | None) -> str:
    """启动时校验 JWT 密钥强度：禁止空值、弱占位符及低于 32 字节的密钥。"""
    hint = '请先生成强随机密钥：python -c "import secrets; print(secrets.token_hex(32))"'
    if not secret or not secret.strip():
        raise RuntimeError(f"未找到 JWT_SECRET_KEY 环境变量。{hint}")

    cleaned = secret.strip()
    if len(cleaned.encode("utf-8")) < MIN_JWT_SECRET_BYTES:
        raise RuntimeError(
            f"JWT_SECRET_KEY 长度不足 {MIN_JWT_SECRET_BYTES} 字节（HS256 建议至少 32 字节）。{hint}"
        )

    lowered = cleaned.lower()
    if any(token in lowered for token in _WEAK_SECRET_SUBSTRINGS):
        raise RuntimeError(f"检测到不安全的默认/占位 JWT_SECRET_KEY。{hint}")

    return cleaned


JWT_SECRET_KEY = validate_jwt_secret(os.getenv("JWT_SECRET_KEY"))
JWT_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", "60"))
ALGORITHM = "HS256"


def hash_password(plain_password: str) -> str:
    """使用 bcrypt 随机加盐哈希明文密码（防御性限制 72 UTF-8 字节上限）。"""
    encoded = plain_password.encode("utf-8")
    if len(encoded) > 72:
        raise ValueError("密码 UTF-8 编码长度不能超过 72 字节")
    hashed = bcrypt.hashpw(encoded, bcrypt.gensalt())
    return hashed.decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    """校验明文密码与数据库中的 bcrypt 哈希是否匹配（超过 72 字节安全返回 False）。"""
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


_DUMMY_PASSWORD_HASH = hash_password("__cs2_reminder_dummy_timing_guard__")


def verify_password_constant_time(plain_password: str, password_hash: str | None) -> bool:
    """恒定耗时校验密码：账号不存在时仍执行一次 dummy bcrypt，防止计时枚举账号。"""
    target_hash = password_hash if password_hash is not None else _DUMMY_PASSWORD_HASH
    matched = verify_password(plain_password, target_hash)
    return bool(password_hash is not None and matched)


def create_access_token(user_id: int, expires_minutes: int | None = None) -> str:
    """签发 JWT Access Token，仅在载荷中写入非敏感的用户ID(sub)与过期时间(exp)。"""
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=expires_minutes or JWT_EXPIRE_MINUTES)
    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": expire,
    }
    return jwt.encode(payload, JWT_SECRET_KEY, algorithm=ALGORITHM)


def decode_access_token(token: str) -> int | None:
    """校验并解析 JWT Token；过期或被篡改时返回 None。"""
    try:
        payload = jwt.decode(token, JWT_SECRET_KEY, algorithms=[ALGORITHM])
        sub = payload.get("sub")
        return int(sub) if sub is not None else None
    except (jwt.InvalidTokenError, ValueError, TypeError):
        return None
