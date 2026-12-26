from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Index, String, UniqueConstraint, func, text
from sqlalchemy.dialects.mysql import BIGINT, SMALLINT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.match import Match
    from app.models.user import User


class ReminderLog(Base):
    __tablename__ = "reminder_logs"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "match_id",
            "remind_before_minutes",
            name="uk_user_match_window",
        ),
        Index("idx_match_id", "match_id"),
        Index("idx_status_created_at", "status", "created_at"),
    )

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), primary_key=True, autoincrement=True, comment="提醒记录ID"
    )
    user_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        comment="接收提醒的用户ID",
    )
    match_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey("matches.id", ondelete="CASCADE"),
        nullable=False,
        comment="对应比赛ID",
    )
    remind_before_minutes: Mapped[int] = mapped_column(
        SMALLINT(unsigned=True),
        nullable=False,
        default=30,
        server_default=text("30"),
        comment="提前多少分钟提醒",
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="pending",
        server_default="pending",
        comment="发送状态：pending / sent / failed",
    )
    error_message: Mapped[str | None] = mapped_column(
        String(500), nullable=True, default=None, comment="发送失败原因"
    )
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, default=None, comment="实际发送时间（UTC）"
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

    user: Mapped["User"] = relationship("User")
    match: Mapped["Match"] = relationship("Match")
