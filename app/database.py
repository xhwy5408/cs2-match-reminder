import os
from collections.abc import Generator

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

# 从项目根目录的 .env 文件加载环境变量
load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    raise RuntimeError("未找到 DATABASE_URL 环境变量，请先在 .env 中配置")

# 创建数据库引擎（内置连接池）
# pool_pre_ping=True：每次取连接前先探活，避免 MySQL 空闲断连报错
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10,
)

# 创建数据库会话工厂：每个 HTTP 请求用它生成一个独立的 Session
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


# 所有 ORM 模型（后续第 2 步要写的表对应类）的基类
class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    """FastAPI 依赖注入函数：为每个请求提供数据库会话，请求结束自动关闭。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
