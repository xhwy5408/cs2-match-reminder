from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Index, UniqueConstraint, func
from sqlalchemy.dialects.mysql import BIGINT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.team import Team
    from app.models.user import User


class Subscription(Base):
    __tablename__ = "subscriptions"
    __table_args__ = (
        UniqueConstraint("user_id", "team_id", name="uk_user_team"),
        Index("idx_team_id", "team_id"),
    )

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True), primary_key=True, autoincrement=True, comment="订阅记录ID"
    )
    user_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        comment="用户ID",
    )
    team_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey("teams.id", ondelete="CASCADE"),
        nullable=False,
        comment="战队ID",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), comment="订阅时间"
    )

    # ORM 关联关系：配合 joinedload(Subscription.team) 一次 JOIN 查出战队详情，避免 N+1 查询
    user: Mapped["User"] = relationship("User")
    team: Mapped["Team"] = relationship("Team")
