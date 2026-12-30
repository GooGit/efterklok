from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import AuthDep
from app.database import get_db
from app.models import Activity
from app.schemas import ActivityCreate, ActivityOut

router = APIRouter(prefix="/api/activities", tags=["activities"])


def _to_activity_out(a: Activity) -> ActivityOut:
    return ActivityOut(
        id=a.id,
        activity_type=a.activity_type,
        started_at=a.started_at,
        duration_min=a.duration_min,
        intensity=a.intensity,
        note=a.note,
        distance_km=float(a.distance_km) if a.distance_km is not None else None,
        avg_hr=a.avg_hr,
        max_hr=a.max_hr,
        calories_kcal=a.calories_kcal,
        steps=a.steps,
        source=a.source,
        meal_id=a.meal_id,
    )


@router.get("", response_model=list[ActivityOut])
async def list_activities(
    _auth: AuthDep,
    db: AsyncSession = Depends(get_db),
    days: int = Query(7, ge=1, le=90),
) -> list[ActivityOut]:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    stmt = (
        select(Activity)
        .where(Activity.started_at >= since)
        .order_by(desc(Activity.started_at))
    )
    rows = list((await db.execute(stmt)).scalars().all())
    return [_to_activity_out(r) for r in rows]


@router.post("", response_model=ActivityOut, status_code=status.HTTP_201_CREATED)
async def create_activity(
    body: ActivityCreate,
    _auth: AuthDep,
    db: AsyncSession = Depends(get_db),
) -> ActivityOut:
    act = Activity(
        activity_type=body.activity_type,
        started_at=body.started_at,
        duration_min=body.duration_min,
        intensity=body.intensity,
        note=body.note.strip() if body.note and body.note.strip() else None,
        distance_km=Decimal(str(body.distance_km)) if body.distance_km is not None else None,
        avg_hr=body.avg_hr,
        max_hr=body.max_hr,
        calories_kcal=body.calories_kcal,
        steps=body.steps,
        source="manual",
    )
    db.add(act)
    await db.commit()
    await db.refresh(act)
    return _to_activity_out(act)


@router.delete("/{activity_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_activity(
    activity_id: UUID,
    _auth: AuthDep,
    db: AsyncSession = Depends(get_db),
) -> None:
    act = await db.get(Activity, activity_id)
    if not act:
        raise HTTPException(status_code=404, detail="Aktiviteten hittades inte")
    await db.delete(act)
    await db.commit()
