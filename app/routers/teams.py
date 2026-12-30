from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.deps import require_admin
from app.core.redis_client import (
    bump_cache_version,
    cache_get_json,
    cache_set_json,
    get_cache_version,
)
from app.database import get_db
from app.models.team import Team
from app.models.user import User
from app.schemas.team import TeamCreate, TeamOut, TeamUpdate

router = APIRouter(prefix="/teams", tags=["Teams"])


@router.post("", response_model=TeamOut, status_code=status.HTTP_201_CREATED, summary="新增战队（仅管理员）")
def create_team(
    payload: TeamCreate,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    team = Team(**payload.model_dump())
    db.add(team)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="战队名称或 external_id 已存在",
        )
    db.refresh(team)
    bump_cache_version("teams")
    return team


@router.get("", response_model=list[TeamOut], summary="查询战队列表")
def list_teams(
    response: Response,
    keyword: str | None = Query(default=None, max_length=64, description="按战队全称或简称模糊搜索"),
    skip: int = Query(default=0, ge=0, le=10000, description="跳过的条数（分页偏移）"),
    limit: int = Query(default=20, ge=1, le=100, description="每页最多返回条数"),
    db: Session = Depends(get_db),
):
    ver = get_cache_version("teams")
    # 缓存键与 SQL 查询统一使用归一化后的关键词，避免缓存错配
    kw_norm = (keyword or "").strip().lower()
    cache_key = f"cache:teams:v{ver}:kw={kw_norm}:skip={skip}:limit={limit}"
    if ver is not None:
        cached, redis_ok = cache_get_json(cache_key)
        if cached is not None:
            response.headers["X-Cache"] = "HIT"
            return cached
    else:
        redis_ok = False

    stmt = select(Team)
    if kw_norm:
        pattern = f"%{kw_norm}%"
        stmt = stmt.where(or_(Team.name.ilike(pattern), Team.short_name.ilike(pattern)))
    stmt = stmt.order_by(Team.id.asc()).offset(skip).limit(limit)
    rows = list(db.scalars(stmt).all())
    serialized = [TeamOut.model_validate(t).model_dump(mode="json") for t in rows]

    if ver is not None and redis_ok:
        wrote = cache_set_json(cache_key, serialized)
        response.headers["X-Cache"] = "MISS" if wrote else "BYPASS"
    else:
        response.headers["X-Cache"] = "BYPASS"

    return serialized


@router.get("/{team_id}", response_model=TeamOut, summary="查询单支战队详情")
def get_team(team_id: int, db: Session = Depends(get_db)):
    team = db.get(Team, team_id)
    if not team:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="战队不存在")
    return team


@router.patch("/{team_id}", response_model=TeamOut, summary="局部更新战队信息（仅管理员）")
def update_team(
    team_id: int,
    payload: TeamUpdate,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    team = db.get(Team, team_id)
    if not team:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="战队不存在")

    update_data = payload.model_dump(exclude_unset=True)
    if "name" in update_data and update_data["name"] is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="战队名称不能为空",
        )

    for field, value in update_data.items():
        setattr(team, field, value)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="战队名称或 external_id 已被其他战队占用",
        )
    db.refresh(team)
    bump_cache_version("teams")
    bump_cache_version("matches")
    return team


@router.delete("/{team_id}", status_code=status.HTTP_204_NO_CONTENT, summary="删除战队（仅管理员）")
def delete_team(
    team_id: int,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    team = db.get(Team, team_id)
    if not team:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="战队不存在")

    db.delete(team)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="该战队已有赛程记录关联，无法直接删除",
        )
    bump_cache_version("teams")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
