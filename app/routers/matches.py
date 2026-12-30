from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload

from app.core.deps import get_current_user, require_admin
from app.core.redis_client import cache_get_json, cache_set_json, get_cache_version
from app.database import get_db
from app.models.match import Match
from app.models.subscription import Subscription
from app.models.user import User
from app.schemas.match import MatchOut, MatchSyncResult
from app.services.match_sync import sync_matches

router = APIRouter(prefix="/matches", tags=["Matches"])

MatchStatus = Literal["upcoming", "live", "finished", "cancelled"]


@router.post("/sync", response_model=MatchSyncResult, summary="手动触发赛程同步（仅管理员）")
def trigger_match_sync(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    try:
        return sync_matches(db)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))


@router.get("", response_model=list[MatchOut], summary="查询赛程列表")
def list_matches(
    response: Response,
    match_status: MatchStatus | None = Query(
        default=None,
        alias="status",
        description="按状态筛选：upcoming / live / finished / cancelled",
    ),
    team_id: int | None = Query(default=None, gt=0, description="按参赛战队ID筛选"),
    skip: int = Query(default=0, ge=0, le=10000),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    ver = get_cache_version("matches")
    cache_key = (
        f"cache:matches:v{ver}:status={match_status or ''}"
        f":team={team_id or ''}:skip={skip}:limit={limit}"
    )
    if ver is not None:
        cached, redis_ok = cache_get_json(cache_key)
        if cached is not None:
            response.headers["X-Cache"] = "HIT"
            return cached
    else:
        redis_ok = False

    stmt = select(Match).options(joinedload(Match.team_a), joinedload(Match.team_b))
    if match_status:
        stmt = stmt.where(Match.status == match_status)
    if team_id is not None:
        stmt = stmt.where(or_(Match.team_a_id == team_id, Match.team_b_id == team_id))

    stmt = stmt.order_by(Match.start_time.asc()).offset(skip).limit(limit)
    rows = list(db.scalars(stmt).all())
    serialized = [MatchOut.model_validate(m).model_dump(mode="json") for m in rows]

    if ver is not None and redis_ok:
        wrote = cache_set_json(cache_key, serialized)
        response.headers["X-Cache"] = "MISS" if wrote else "BYPASS"
    else:
        response.headers["X-Cache"] = "BYPASS"

    return serialized


# 注意：/mine 必须写在 /{match_id} 之前，否则 FastAPI 会把 "mine" 当作整数 match_id 解析并报 422
@router.get("/mine", response_model=list[MatchOut], summary="查看我订阅战队的赛程")
def list_my_matches(
    match_status: MatchStatus | None = Query(default="upcoming", alias="status", description="默认只看未开赛"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    subscribed_team_ids = list(
        db.scalars(
            select(Subscription.team_id).where(Subscription.user_id == current_user.id)
        ).all()
    )
    if not subscribed_team_ids:
        return []

    stmt = (
        select(Match)
        .options(joinedload(Match.team_a), joinedload(Match.team_b))
        .where(
            or_(
                Match.team_a_id.in_(subscribed_team_ids),
                Match.team_b_id.in_(subscribed_team_ids),
            )
        )
    )
    if match_status:
        stmt = stmt.where(Match.status == match_status)

    stmt = stmt.order_by(Match.start_time.asc())
    return list(db.scalars(stmt).all())


@router.get("/{match_id}", response_model=MatchOut, summary="查询单场比赛详情")
def get_match(match_id: int, db: Session = Depends(get_db)):
    stmt = (
        select(Match)
        .options(joinedload(Match.team_a), joinedload(Match.team_b))
        .where(Match.id == match_id)
    )
    match = db.scalar(stmt)
    if match is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="比赛不存在")
    return match
