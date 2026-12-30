import logging
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import AuthDep
from app.database import get_db
from app.models import Correction
from app.schemas import CorrectionCreate, CorrectionOut
from app.services.nightscout import NightscoutClient, NightscoutError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/corrections", tags=["corrections"])


def _to_correction_out(c: Correction) -> CorrectionOut:
    return CorrectionOut(
        id=c.id,
        occurred_at=c.occurred_at,
        kind=c.kind,
        amount=float(c.amount),
        unit=c.unit,
        note=c.note,
        nightscout_synced=c.nightscout_synced,
        created_at=c.created_at,
    )


@router.get("", response_model=list[CorrectionOut])
async def list_corrections(
    _auth: AuthDep,
    db: AsyncSession = Depends(get_db),
    days: int = Query(7, ge=1, le=90),
) -> list[CorrectionOut]:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    stmt = (
        select(Correction)
        .where(Correction.occurred_at >= since)
        .order_by(desc(Correction.occurred_at))
    )
    rows = list((await db.execute(stmt)).scalars().all())
    return [_to_correction_out(r) for r in rows]


@router.post("", response_model=CorrectionOut, status_code=status.HTTP_201_CREATED)
async def create_correction(
    body: CorrectionCreate,
    _auth: AuthDep,
    db: AsyncSession = Depends(get_db),
) -> CorrectionOut:
    occurred_at = body.occurred_at or datetime.now(timezone.utc)
    clean_note = body.note.strip() if body.note and body.note.strip() else None

    synced = False
    if body.sync_nightscout and body.kind in ("insulin", "carbs"):
        ns = NightscoutClient()
        if ns.is_configured:
            if body.kind == "insulin":
                label = f"Korrigering ({clean_note})" if clean_note else "Korrigering"
                try:
                    await ns.post_bolus_treatment(
                        insulin_u=body.amount,
                        given_at=occurred_at,
                        dish_name=label,
                        event_type="Correction Bolus",
                    )
                    synced = True
                except NightscoutError as exc:
                    logger.warning("Nightscout otillgänglig vid korrigeringsbolus: %s", exc)
            else:
                try:
                    await ns.post_carbs_treatment(
                        carbs_g=body.amount,
                        eaten_at=occurred_at,
                        note=clean_note,
                    )
                    synced = True
                except NightscoutError as exc:
                    logger.warning("Nightscout otillgänglig vid kolhydratkorrigering: %s", exc)

    corr = Correction(
        occurred_at=occurred_at,
        kind=body.kind,
        amount=float(body.amount),
        unit=body.unit.strip(),
        note=clean_note,
        sync_wanted=bool(body.sync_nightscout and body.kind in ("insulin", "carbs")),
        nightscout_synced=synced,
    )
    db.add(corr)
    await db.commit()
    await db.refresh(corr)
    return _to_correction_out(corr)


@router.delete("/{correction_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_correction(
    correction_id: UUID,
    _auth: AuthDep,
    db: AsyncSession = Depends(get_db),
) -> None:
    corr = await db.get(Correction, correction_id)
    if not corr:
        raise HTTPException(status_code=404, detail="Korrigeringen hittades inte")
    await db.delete(corr)
    await db.commit()
