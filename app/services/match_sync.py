from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.redis_client import bump_cache_version
from app.models.match import Match
from app.models.team import Team


@dataclass(frozen=True)
class RawTeam:
    external_id: str
    name: str
    short_name: str


@dataclass(frozen=True)
class RawMatch:
    external_id: str
    tournament_name: str
    team_a: RawTeam
    team_b: RawTeam
    start_time_utc: datetime
    status: str = "upcoming"
    bo_format: int = 3


def fetch_mock_matches() -> list[RawMatch]:
    """
    生成模拟 CS2 赛程数据（后续接入 PandaScore / HLTV 等真实数据源时，只需替换此函数）。
    特意安排一场 15 分钟后开赛的 NaVi vs FaZe，便于测试开赛前 30 分钟邮件提醒。
    """
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)

    navi = RawTeam(external_id="team-navi", name="Natus Vincere", short_name="NaVi")
    faze = RawTeam(external_id="team-faze", name="FaZe Clan", short_name="FaZe")
    vitality = RawTeam(external_id="team-vitality", name="Team Vitality", short_name="Vitality")
    g2 = RawTeam(external_id="team-g2", name="G2 Esports", short_name="G2")

    return [
        RawMatch(
            external_id="mock-iem-001",
            tournament_name="IEM Katowice 2026 - Group A",
            team_a=navi,
            team_b=faze,
            start_time_utc=now_utc + timedelta(minutes=15),
            status="upcoming",
            bo_format=3,
        ),
        RawMatch(
            external_id="mock-iem-002",
            tournament_name="IEM Katowice 2026 - Group B",
            team_a=vitality,
            team_b=g2,
            start_time_utc=now_utc + timedelta(hours=2),
            status="upcoming",
            bo_format=3,
        ),
        RawMatch(
            external_id="mock-major-003",
            tournament_name="PGL Major - Quarterfinal",
            team_a=faze,
            team_b=vitality,
            start_time_utc=now_utc + timedelta(hours=6),
            status="upcoming",
            bo_format=3,
        ),
        RawMatch(
            external_id="mock-blast-004",
            tournament_name="BLAST Premier Spring Final",
            team_a=navi,
            team_b=g2,
            start_time_utc=now_utc + timedelta(hours=24),
            status="upcoming",
            bo_format=5,
        ),
    ]


def _get_or_create_team(db: Session, raw: RawTeam) -> tuple[Team, bool]:
    """按 external_id、全称或简称匹配已有战队（不区分大小写），不存在则自动入库。"""
    team = db.scalar(select(Team).where(Team.external_id == raw.external_id))
    if team is not None:
        return team, False

    stmt = select(Team).where(
        or_(
            func.lower(Team.name) == raw.name.lower(),
            func.lower(Team.short_name) == raw.short_name.lower(),
            func.lower(Team.name) == raw.short_name.lower(),
        )
    )
    team = db.scalar(stmt)
    if team is not None:
        # 复用已有战队（兼容用户之前手动录入的 NaVi / FaZe），顺便补齐 external_id
        if team.external_id is None:
            team.external_id = raw.external_id
        return team, False

    team = Team(
        name=raw.name,
        short_name=raw.short_name,
        external_id=raw.external_id,
    )
    db.add(team)
    db.flush()  # 立即分配自增主键 id，但仍处于同一事务中
    return team, True


def sync_mock_matches(db: Session) -> dict[str, int]:
    """
    将模拟赛程幂等同步到数据库（Upsert）：
    - external_id 不存在：新建比赛
    - external_id 已存在：更新赛事名、对阵、开赛时间、状态和赛制
    """
    raw_matches = fetch_mock_matches()
    created = 0
    updated = 0
    teams_created = 0

    for item in raw_matches:
        team_a, created_a = _get_or_create_team(db, item.team_a)
        team_b, created_b = _get_or_create_team(db, item.team_b)
        teams_created += int(created_a) + int(created_b)

        existing = db.scalar(select(Match).where(Match.external_id == item.external_id))
        if existing is None:
            match = Match(
                external_id=item.external_id,
                tournament_name=item.tournament_name,
                team_a_id=team_a.id,
                team_b_id=team_b.id,
                start_time=item.start_time_utc,
                status=item.status,
                bo_format=item.bo_format,
            )
            db.add(match)
            created += 1
        else:
            existing.tournament_name = item.tournament_name
            existing.team_a_id = team_a.id
            existing.team_b_id = team_b.id
            existing.start_time = item.start_time_utc
            existing.status = item.status
            existing.bo_format = item.bo_format
            updated += 1

    db.commit()
    bump_cache_version("matches")
    if teams_created > 0:
        bump_cache_version("teams")
    return {
        "total_fetched": len(raw_matches),
        "created": created,
        "updated": updated,
        "teams_created": teams_created,
    }
