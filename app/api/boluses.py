import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import AuthDep
from app.database import get_db
from app.models import PendingBolus
from app.schemas import PendingBolusCreate, PendingBolusOut
from app.services.nightscout import NightscoutClient, NightscoutError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/boluses", tags=["boluses"])

PENDING_BOLUS_WINDOW_MIN = 90


def _to_pending_out(pb: PendingBolus) -> PendingBolusOut:
    return PendingBolusOut(
        id=pb.id,
        insulin_u=float(pb.insulin_u),
        given_at=pb.given_at,
        note=pb.note,
        ns_treatment_id=pb.ns_treatment_id,
        nightscout_synced=pb.nightscout_synced,
        meal_id=pb.meal_id,
        created_at=pb.created_at,
    )


@router.get("/pending", response_model=PendingBolusOut | None)
async def get_active_pending_bolus(
    _auth: AuthDep,
    db: AsyncSession = Depends(get_db),
) -> PendingBolusOut | None:
    """Returnerar senaste okopplade förbolusen inom 90 minuter (eller None)."""
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=PENDING_BOLUS_WINDOW_MIN)
    stmt = (
        select(PendingBolus)
        .where(
            PendingBolus.meal_id.is_(None),
            PendingBolus.dismissed.is_(False),
            PendingBolus.given_at >= cutoff,
        )
        .order_by(desc(PendingBolus.given_at))
        .limit(1)
    )
    pb = (await db.execute(stmt)).scalar_one_or_none()
    return _to_pending_out(pb) if pb else None


@router.post("/pending", response_model=PendingBolusOut, status_code=status.HTTP_201_CREATED)
async def create_pending_bolus(
    body: PendingBolusCreate,
    _auth: AuthDep,
    db: AsyncSession = Depends(get_db),
) -> PendingBolusOut:
    """Sparar en förbolus inför kommande måltid och skickar till Nightscout direkt om möjligt."""
    given_at = body.given_at or datetime.now(timezone.utc)
    if given_at.tzinfo is None:
        given_at = given_at.replace(tzinfo=timezone.utc)

    clean_note = body.note.strip() if body.note and body.note.strip() else None
    pb = PendingBolus(
        insulin_u=Decimal(str(round(body.insulin_u, 2))),
        given_at=given_at,
        note=clean_note,
    )

    ns = NightscoutClient()
    if ns.is_configured:
        try:
            dish_label = f"Förbolus ({clean_note})" if clean_note else "Förbolus inför måltid"
            ns_id = await ns.post_bolus_treatment(
                insulin_u=body.insulin_u,
                given_at=given_at,
                dish_name=dish_label,
            )
            pb.ns_treatment_id = ns_id or "synced-no-id"
            pb.nightscout_synced = True
        except NightscoutError as exc:
            logger.warning("Kunde inte skicka förbolus till Nightscout direkt: %s", exc)

    db.add(pb)
    await db.commit()
    await db.refresh(pb)
    return _to_pending_out(pb)


@router.delete("/pending/{bolus_id}", status_code=status.HTTP_204_NO_CONTENT)
async def dismiss_pending_bolus(
    bolus_id: UUID,
    _auth: AuthDep,
    db: AsyncSession = Depends(get_db),
) -> None:
    """Avbryter/döljer en väntande förbolus så att den inte kopplas till nästa måltidsfoto."""
    pb = await db.get(PendingBolus, bolus_id)
    if not pb:
        raise HTTPException(status_code=404, detail="Förbolus hittades inte")
    pb.dismissed = True
    await db.commit()
