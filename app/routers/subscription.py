from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.deps import get_current_user
from app.database import get_db
from app.models.subscription import Subscription
from app.models.team import Team
from app.models.user import User
from app.schemas.subscription import SubscriptionCreate, SubscriptionOut

router = APIRouter(prefix="/subscriptions", tags=["Subscriptions"])


@router.post("", response_model=SubscriptionOut, status_code=status.HTTP_201_CREATED, summary="订阅战队")
def create_subscription(
    payload: SubscriptionCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    team = db.get(Team, payload.team_id)
    if team is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="战队不存在")

    sub = Subscription(user_id=current_user.id, team_id=team.id)
    db.add(sub)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="你已经订阅过该战队了",
        )

    stmt = (
        select(Subscription)
        .options(joinedload(Subscription.team))
        .where(Subscription.id == sub.id)
    )
    return db.scalar(stmt)


@router.get("", response_model=list[SubscriptionOut], summary="查看我订阅的战队列表")
def list_my_subscriptions(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    stmt = (
        select(Subscription)
        .options(joinedload(Subscription.team))
        .where(Subscription.user_id == current_user.id)
        .order_by(Subscription.created_at.desc())
    )
    return list(db.scalars(stmt).all())


@router.delete("/{team_id}", status_code=status.HTTP_204_NO_CONTENT, summary="取消订阅战队")
def delete_subscription(
    team_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    stmt = select(Subscription).where(
        Subscription.user_id == current_user.id,
        Subscription.team_id == team_id,
    )
    sub = db.scalar(stmt)
    if sub is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="未找到该战队的订阅记录")

    db.delete(sub)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
