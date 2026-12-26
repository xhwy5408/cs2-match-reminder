from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Index, String, func, text
from sqlalchemy.dialects.mysql import BIGINT, TINYINT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.team import Team


class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (
        Index("idx_status_start_time", "status", "start_time"),
        Index("idx_team_a_id", "team_a_id"),
        Index("idx_team_b_id", "team_b_id"),
    )

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), primary_key=True, autoincrement=True, comment="比赛ID"
    )
    external_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, unique=True, default=None, comment="外部数据源比赛ID"
    )
    tournament_name: Mapped[str] = mapped_column(
        String(150), nullable=False, comment="赛事名称"
    )
    team_a_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey("teams.id"),
        nullable=False,
        comment="A队ID",
    )
    team_b_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey("teams.id"),
        nullable=False,
        comment="B队ID",
    )
    start_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, comment="预计开赛时间（UTC）"
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="upcoming",
        server_default="upcoming",
        comment="状态：upcoming / live / finished / cancelled",
    )
    bo_format: Mapped[int] = mapped_column(
        TINYINT(unsigned=True),
        nullable=False,
        default=3,
        server_default=text("3"),
        comment="赛制：1=BO1, 3=BO3, 5=BO5",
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

    # 同一张表有两个外键指向 teams.id，必须显式声明 foreign_keys
    team_a: Mapped["Team"] = relationship("Team", foreign_keys=[team_a_id])
    team_b: Mapped["Team"] = relationship("Team", foreign_keys=[team_b_id])
