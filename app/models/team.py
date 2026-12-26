from datetime import datetime

from sqlalchemy import DateTime, String, func
from sqlalchemy.dialects.mysql import BIGINT
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Team(Base):
    __tablename__ = "teams"

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), primary_key=True, autoincrement=True, comment="战队ID"
    )
    name: Mapped[str] = mapped_column(
        String(100), nullable=False, unique=True, comment="战队全称"
    )
    short_name: Mapped[str | None] = mapped_column(
        String(20), nullable=True, default=None, comment="战队简称"
    )
    logo_url: Mapped[str | None] = mapped_column(
        String(255), nullable=True, default=None, comment="队标链接"
    )
    external_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, unique=True, default=None, comment="外部数据源战队ID"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), comment="创建时间"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
        comment="更新时间",
    )
