import json
import os
import ssl
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

from dotenv import load_dotenv
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.redis_client import bump_cache_version
from app.models.match import Match
from app.models.team import Team

load_dotenv()

PANDASCORE_BASE_URL = "https://api.pandascore.co"


@dataclass(frozen=True)
class RawTeam:
    external_id: str
    name: str
    short_name: str | None = None
    logo_url: str | None = None


@dataclass(frozen=True)
class RawMatch:
    external_id: str
    tournament_name: str
    team_a: RawTeam
    team_b: RawTeam
    start_time_utc: datetime
    status: str = "upcoming"
    bo_format: int = 3


def _clean_text(value: str | None, max_len: int) -> str:
    """清理控制字符并按数据库列长度截断。"""
    if not value:
        return ""
    cleaned = "".join(ch for ch in str(value) if ord(ch) >= 32 and ord(ch) != 127).strip()
    return cleaned[:max_len]


def _safe_logo_url(value: str | None) -> str | None:
    """仅保留合法的 http/https 队标链接（不超过 255 字符）。"""
    if not value:
        return None
    cleaned = _clean_text(value, 255)
    if not cleaned:
        return None
    parsed = urllib_parse.urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return None
    return cleaned


def _parse_utc_datetime(iso_str: str | None) -> datetime | None:
    """将 ISO-8601 UTC 时间字符串解析为无 tzinfo 的 UTC datetime（适配 MySQL DATETIME）。"""
    if not iso_str:
        return None
    try:
        raw = iso_str.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc)
        return dt.replace(tzinfo=None, microsecond=0)
    except (ValueError, TypeError):
        return None


def _map_pandascore_status(raw_status: str | None) -> str:
    mapping = {
        "not_started": "upcoming",
        "running": "live",
        "finished": "finished",
        "canceled": "cancelled",
        "postponed": "cancelled",
    }
    return mapping.get((raw_status or "").strip().lower(), "upcoming")


def _build_tournament_name(item: dict) -> str:
    parts: list[str] = []
    league = (item.get("league") or {}).get("name")
    serie = (item.get("serie") or {}).get("full_name") or (item.get("serie") or {}).get("name")
    tournament = (item.get("tournament") or {}).get("name")

    for raw in (league, serie, tournament):
        text = _clean_text(raw, 150)
        if text and text.lower() not in {p.lower() for p in parts}:
            parts.append(text)

    if parts:
        return " - ".join(parts)[:150]
    fallback = _clean_text(item.get("name"), 150)
    return fallback or "CS2 Official Match"


def parse_pandascore_matches(items: list[dict]) -> tuple[list[RawMatch], int]:
    """
    将 PandaScore CS2 原始比赛 JSON 列表转换为内部 RawMatch。
    会自动跳过尚未确定对阵双方（TBD）、缺少战队 ID/名称或缺少开赛时间的比赛。
    """
    parsed_matches: list[RawMatch] = []
    skipped = 0

    for item in items:
        if not isinstance(item, dict):
            skipped += 1
            continue

        match_id = item.get("id")
        opponents = item.get("opponents") or []
        if not match_id or len(opponents) < 2:
            skipped += 1
            continue

        opp_a = (opponents[0] or {}).get("opponent") or {}
        opp_b = (opponents[1] or {}).get("opponent") or {}
        team_a_id = opp_a.get("id")
        team_b_id = opp_b.get("id")
        team_a_name = _clean_text(opp_a.get("name"), 100)
        team_b_name = _clean_text(opp_b.get("name"), 100)

        start_utc = _parse_utc_datetime(item.get("begin_at") or item.get("scheduled_at"))
        if not team_a_id or not team_b_id or not team_a_name or not team_b_name or start_utc is None:
            skipped += 1
            continue

        raw_bo = item.get("number_of_games")
        bo_format = raw_bo if isinstance(raw_bo, int) and 1 <= raw_bo <= 9 else 3

        team_a_short = _clean_text(opp_a.get("acronym"), 20) or None
        team_b_short = _clean_text(opp_b.get("acronym"), 20) or None

        parsed_matches.append(
            RawMatch(
                external_id=f"ps-match-{match_id}",
                tournament_name=_build_tournament_name(item),
                team_a=RawTeam(
                    external_id=f"ps-team-{team_a_id}",
                    name=team_a_name,
                    short_name=team_a_short,
                    logo_url=_safe_logo_url(opp_a.get("image_url")),
                ),
                team_b=RawTeam(
                    external_id=f"ps-team-{team_b_id}",
                    name=team_b_name,
                    short_name=team_b_short,
                    logo_url=_safe_logo_url(opp_b.get("image_url")),
                ),
                start_time_utc=start_utc,
                status=_map_pandascore_status(item.get("status")),
                bo_format=bo_format,
            )
        )

    return parsed_matches, skipped


def _request_pandascore_json(url: str, token: str) -> list[dict]:
    req = urllib_request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "User-Agent": "cs2-match-reminder/1.0",
        },
        method="GET",
    )
    ssl_context = ssl.create_default_context()
    try:
        with urllib_request.urlopen(req, timeout=15, context=ssl_context) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib_error.HTTPError as exc:
        if exc.code in {401, 403}:
            raise RuntimeError(f"PandaScore 鉴权失败 (HTTP {exc.code})，请检查 PANDASCORE_API_TOKEN 是否有效") from None
        if exc.code == 429:
            raise RuntimeError("PandaScore 请求过于频繁 (HTTP 429)，请稍后再试") from None
        raise RuntimeError(f"PandaScore 接口返回异常 (HTTP {exc.code})") from None
    except urllib_error.URLError as exc:
        raise RuntimeError(f"连接 PandaScore 失败: {exc.reason}") from None
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise RuntimeError(f"PandaScore 返回数据解析失败: {exc}") from None

    if not isinstance(data, list):
        raise RuntimeError("PandaScore 返回格式异常（预期为 JSON 数组）")
    return data


def fetch_pandascore_matches() -> tuple[list[RawMatch], int]:
    """从 PandaScore 官方 CS2 API 拉取进行中（live）与即将开赛（upcoming）的比赛。"""
    token = os.getenv("PANDASCORE_API_TOKEN", "").strip()
    if not token:
        raise RuntimeError("未配置 PANDASCORE_API_TOKEN，请在 .env 中填入 PandaScore API Token")

    try:
        page_size = int(os.getenv("PANDASCORE_PAGE_SIZE", "50"))
    except ValueError:
        page_size = 50
    page_size = max(1, min(100, page_size))

    running_url = f"{PANDASCORE_BASE_URL}/csgo/matches/running?page[size]=20"
    upcoming_url = (
        f"{PANDASCORE_BASE_URL}/csgo/matches/upcoming"
        f"?sort=begin_at&page[size]={page_size}"
    )

    running_items = _request_pandascore_json(running_url, token)
    upcoming_items = _request_pandascore_json(upcoming_url, token)

    deduped: dict[int, dict] = {}
    for item in running_items + upcoming_items:
        if isinstance(item, dict) and item.get("id") is not None:
            deduped[int(item["id"])] = item

    return parse_pandascore_matches(list(deduped.values()))


def fetch_mock_matches() -> list[RawMatch]:
    """
    生成模拟 CS2 赛程数据（本地无 Token 调试用）。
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


def _get_or_create_team(db: Session, raw: RawTeam) -> tuple[Team, bool, bool]:
    """
    按 external_id 或全称（不区分大小写）匹配已有战队，不存在则自动入库。
    返回 (team, created, updated_meta)。
    """
    team = db.scalar(select(Team).where(Team.external_id == raw.external_id))
    if team is None:
        team = db.scalar(select(Team).where(func.lower(Team.name) == raw.name.lower()))

    if team is not None:
        updated_meta = False
        if team.external_id is None:
            team.external_id = raw.external_id
            updated_meta = True
        if team.short_name is None and raw.short_name:
            team.short_name = raw.short_name
            updated_meta = True
        if raw.logo_url and not team.logo_url:
            team.logo_url = raw.logo_url
            updated_meta = True
        return team, False, updated_meta

    team = Team(
        name=raw.name,
        short_name=raw.short_name,
        logo_url=raw.logo_url,
        external_id=raw.external_id,
    )
    db.add(team)
    db.flush()  # 立即分配自增主键 id，但仍处于同一事务中
    return team, True, False


def sync_matches(db: Session, source: str | None = None) -> dict[str, int | str]:
    """
    根据 MATCH_DATA_SOURCE（mock / pandascore）幂等同步赛程到数据库（Upsert）。
    """
    selected = (source or os.getenv("MATCH_DATA_SOURCE", "mock")).strip().lower()
    if selected == "mock":
        raw_matches = fetch_mock_matches()
        skipped = 0
    elif selected == "pandascore":
        raw_matches, skipped = fetch_pandascore_matches()
    else:
        raise ValueError(f"不支持的 MATCH_DATA_SOURCE: {selected}（仅支持 mock 或 pandascore）")

    created = 0
    updated = 0
    teams_created = 0
    teams_updated = False

    for item in raw_matches:
        team_a, created_a, upd_a = _get_or_create_team(db, item.team_a)
        team_b, created_b, upd_b = _get_or_create_team(db, item.team_b)
        teams_created += int(created_a) + int(created_b)
        teams_updated = teams_updated or upd_a or upd_b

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
    if teams_created > 0 or teams_updated:
        bump_cache_version("teams")
    return {
        "source": selected,
        "total_fetched": len(raw_matches),
        "created": created,
        "updated": updated,
        "teams_created": teams_created,
        "skipped": skipped,
    }


def sync_mock_matches(db: Session) -> dict[str, int | str]:
    """向后兼容的模拟赛程同步入口。"""
    return sync_matches(db, source="mock")
