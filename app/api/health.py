import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Body, Depends
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import AuthDep, WebhookAuthDep
from app.config import get_settings
from app.database import get_db
from app.models import Activity, HealthMetric
from app.schemas import HealthSyncRequest, HealthTodayOut, NightscoutCurrentOut
from app.services.history_service import build_live_diabetes_context
from app.services.nightscout import NightscoutClient

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/health", tags=["health"])
ns_router = APIRouter(prefix="/api/nightscout", tags=["nightscout"])

HC_EXERCISE_MAP: dict[str, str] = {
    "RUNNING": "running",
    "RUNNING_TREADMILL": "running",
    "JOGGING": "running",
    "56": "running",
    "57": "running",
    "WALKING": "walk",
    "HIKING": "walk",
    "79": "walk",
    "37": "walk",
    "BIKING": "cycling",
    "BIKING_STATIONARY": "cycling",
    "CYCLING": "cycling",
    "8": "cycling",
    "9": "cycling",
    "STRENGTH_TRAINING": "gym",
    "WEIGHTLIFTING": "gym",
    "CALISTHENICS": "gym",
    "HIGH_INTENSITY_INTERVAL_TRAINING": "gym",
    "BOOT_CAMP": "gym",
    "WORKOUT": "gym",
    "GYM": "gym",
    "10": "gym",
    "13": "gym",
    "36": "gym",
    "70": "gym",
    "81": "gym",
}

AWAKE_SLEEP_STAGES = {"AWAKE", "OUT_OF_BED", "AWAKE_IN_BED", "UNKNOWN", "0", "1", "3", "7"}

GENERIC_ACTIVITY_NOTES = {
    "strength training",
    "workout",
    "exercise",
    "walk",
    "walking",
    "run",
    "running",
    "cycling",
    "biking",
    "gym",
    "other",
    "other workout",
}

INTENSITY_RANK = {"low": 1, "moderate": 2, "high": 3}


def _pick_best_note(a: str | None, b: str | None) -> str | None:
    """Föredrar beskrivande passtitel (t.ex. 'Ben - Maskiner - Dag 1') framför generiska ('Strength training')."""
    a_clean = a.strip() if a and a.strip() else None
    b_clean = b.strip() if b and b.strip() else None
    if not a_clean:
        return b_clean
    if not b_clean:
        return a_clean
    a_gen = a_clean.lower() in GENERIC_ACTIVITY_NOTES
    b_gen = b_clean.lower() in GENERIC_ACTIVITY_NOTES
    if a_gen and not b_gen:
        return b_clean
    if b_gen and not a_gen:
        return a_clean
    return a_clean if len(a_clean) >= len(b_clean) else b_clean


def _pick_higher_intensity(a: str | None, b: str | None) -> str:
    a_val = a if a in INTENSITY_RANK else "moderate"
    b_val = b if b in INTENSITY_RANK else "moderate"
    return a_val if INTENSITY_RANK[a_val] >= INTENSITY_RANK[b_val] else b_val


def _parse_iso_dt(raw: Any) -> datetime | None:
    if isinstance(raw, datetime):
        dt = raw
    elif isinstance(raw, (int, float)):
        # Unix epoch in seconds or milliseconds
        val = float(raw)
        if val > 1e12:
            val /= 1000.0
        dt = datetime.fromtimestamp(val, tz=timezone.utc)
    elif isinstance(raw, str) and raw.strip():
        txt = raw.strip().replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(txt)
        except ValueError:
            return None
    else:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _hour_floor_utc(dt: datetime) -> datetime:
    utc = dt.astimezone(timezone.utc)
    return utc.replace(minute=0, second=0, microsecond=0)


def _local_day_bounds_utc(dt: datetime) -> tuple[datetime, datetime]:
    settings = get_settings()
    local = dt.astimezone(settings.tz)
    start_local = local.replace(hour=0, minute=0, second=0, microsecond=0)
    end_local = start_local + timedelta(days=1)
    return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc)


def _map_hc_activity_type(raw_type: Any, title_hint: Any = None) -> str:
    for candidate in (raw_type, title_hint):
        if candidate is None:
            continue
        key = str(candidate).strip().upper().replace(" ", "_").replace("-", "_")
        if not key:
            continue
        if key in HC_EXERCISE_MAP:
            return HC_EXERCISE_MAP[key]
        low = key.lower()
        if low in ("gym", "walk", "cycling", "running", "other"):
            return low
        if "run" in low or "löp" in low or "jogg" in low:
            return "running"
        if "walk" in low or "hike" in low or "promenad" in low or "gång" in low:
            return "walk"
        if "cycl" in low or "bik" in low or "cykel" in low:
            return "cycling"
        if "gym" in low or "strength" in low or "weight" in low or "styrk" in low or "hiit" in low:
            return "gym"
    return "other"


def _infer_intensity(avg_hr: int | None, activity_type: str) -> str:
    if avg_hr is not None:
        if avg_hr >= 150:
            return "high"
        if avg_hr >= 120:
            return "moderate"
        return "low"
    return "low" if activity_type == "walk" else "moderate"


async def _upsert_health_metric(
    db: AsyncSession,
    *,
    metric_type: str,
    period_start: datetime,
    period_end: datetime,
    value: float,
    source: str,
    keep_max: bool = False,
) -> None:
    """Idempotent UPSERT på (metric_type, period_start) så upprepade Health Connect-synkar aldrig skapar dubbletter."""
    dec_val = Decimal(str(round(float(value), 2)))
    ins = pg_insert(HealthMetric).values(
        metric_type=metric_type,
        period_start=period_start,
        period_end=period_end,
        value=dec_val,
        source=source,
    )
    new_val_expr = func.greatest(HealthMetric.value, ins.excluded.value) if keep_max else ins.excluded.value
    stmt = ins.on_conflict_do_update(
        index_elements=["metric_type", "period_start"],
        set_={
            "period_end": ins.excluded.period_end,
            "value": new_val_expr,
            "source": ins.excluded.source,
            "created_at": func.now(),
        },
    )
    await db.execute(stmt)


def _merge_activity_into(
    target: Activity,
    *,
    started_at: datetime,
    duration_min: int,
    intensity: str | None,
    note: str | None,
    distance_km: float | None,
    avg_hr: int | None,
    max_hr: int | None,
    calories_kcal: int | None,
    steps: int | None,
    replace_time: bool,
) -> None:
    """Slår ihop tidsintervall, puls, makros och bästa notering in i target utan att tappa data."""
    clamped_dur = max(1, min(1440, int(duration_min)))
    if replace_time:
        target.started_at = started_at
        target.duration_min = clamped_dur
    else:
        t_end = target.started_at + timedelta(minutes=target.duration_min or 60)
        in_end = started_at + timedelta(minutes=clamped_dur)
        merged_start = min(target.started_at, started_at)
        merged_end = max(t_end, in_end)
        target.started_at = merged_start
        target.duration_min = max(1, min(1440, int(round((merged_end - merged_start).total_seconds() / 60.0))))

    if avg_hr is not None:
        target.avg_hr = max(target.avg_hr, int(avg_hr)) if target.avg_hr is not None else int(avg_hr)
    if max_hr is not None:
        target.max_hr = max(target.max_hr, int(max_hr)) if target.max_hr is not None else int(max_hr)
    if distance_km is not None:
        dec_d = Decimal(str(round(float(distance_km), 2)))
        target.distance_km = max(target.distance_km, dec_d) if target.distance_km is not None else dec_d
    if calories_kcal is not None:
        target.calories_kcal = (
            max(target.calories_kcal, int(calories_kcal)) if target.calories_kcal is not None else int(calories_kcal)
        )
    if steps is not None:
        target.steps = max(target.steps, int(steps)) if target.steps is not None else int(steps)

    if target.avg_hr is not None:
        target.intensity = _infer_intensity(target.avg_hr, target.activity_type)
    elif intensity:
        target.intensity = _pick_higher_intensity(target.intensity, intensity)

    target.note = _pick_best_note(target.note, note)


async def deduplicate_existing_activities(db: AsyncSession) -> int:
    """
    Slår ihop befintliga överlappande dubbelpass av samma activity_type i databasen
    (t.ex. när både Pixel Watch/Fitbit och en gymapp skrivit samma pass till Health Connect,
    eller när ett manuellt pass ligger inom ±60 min från ett synkat pass).
    """
    res = await db.execute(select(Activity).order_by(Activity.started_at.asc(), Activity.created_at.asc()))
    rows = list(res.scalars().all())
    if len(rows) < 2:
        return 0

    by_type: dict[str, list[Activity]] = defaultdict(list)
    for r in rows:
        by_type[r.activity_type].append(r)

    removed = 0
    for act_list in by_type.values():
        kept: list[Activity] = []
        for act in act_list:
            if not kept:
                kept.append(act)
                continue

            prev = kept[-1]
            prev_end = prev.started_at + timedelta(minutes=prev.duration_min or 60)
            act_end = act.started_at + timedelta(minutes=act.duration_min or 60)
            overlaps = act.started_at < prev_end and act_end > prev.started_at
            diff_sec = abs((act.started_at - prev.started_at).total_seconds())
            either_manual = prev.external_id is None or act.external_id is None

            should_merge = overlaps or (either_manual and diff_sec <= 3600) or (not either_manual and diff_sec <= 900)
            if not should_merge:
                kept.append(act)
                continue

            if prev.external_id is None and act.external_id is not None:
                # Behåll det synkade passets tider/external_id, för över meal_id & bästa notering
                act.meal_id = act.meal_id or prev.meal_id
                act.note = _pick_best_note(act.note, prev.note)
                if act.avg_hr is None and prev.avg_hr is not None:
                    act.avg_hr = prev.avg_hr
                await db.delete(prev)
                kept[-1] = act
            elif prev.external_id is not None and act.external_id is None:
                prev.meal_id = prev.meal_id or act.meal_id
                prev.note = _pick_best_note(prev.note, act.note)
                await db.delete(act)
            else:
                _merge_activity_into(
                    prev,
                    started_at=act.started_at,
                    duration_min=act.duration_min or 60,
                    intensity=act.intensity,
                    note=act.note,
                    distance_km=float(act.distance_km) if act.distance_km is not None else None,
                    avg_hr=act.avg_hr,
                    max_hr=act.max_hr,
                    calories_kcal=act.calories_kcal,
                    steps=act.steps,
                    replace_time=False,
                )
                prev.meal_id = prev.meal_id or act.meal_id
                await db.delete(act)
            removed += 1

    if removed:
        await db.flush()
        logger.info("Rensade och slog ihop %d överlappande dubbelpass i activities", removed)
    return removed


async def _upsert_synced_activity(
    db: AsyncSession,
    *,
    activity_type: str,
    started_at: datetime,
    duration_min: int,
    intensity: str,
    note: str | None,
    distance_km: float | None,
    avg_hr: int | None,
    max_hr: int | None,
    calories_kcal: int | None,
    steps: int | None,
    external_id: str | None,
) -> None:
    """
    Idempotent upsert för träningspass med dubblettskydd mot både:
    - manuella/planerade pass (external_id IS NULL inom ±60 min eller överlapp)
    - andra synkade pass från olika Health Connect-appar (t.ex. Pixel Watch/Fitbit + gymapp som överlappar i tid eller ligger inom ±15 min).
    """
    safe_ext_id = external_id or f"hc:{activity_type}:{int(started_at.timestamp())}"
    clamped_dur = max(1, min(1440, int(duration_min)))
    synced_end = started_at + timedelta(minutes=clamped_dur)

    existing_synced = (
        await db.execute(
            select(Activity)
            .where(Activity.source == "sync", Activity.external_id == safe_ext_id)
            .limit(1)
        )
    ).scalar_one_or_none()

    # Sök ALLA befintliga pass av samma typ i närområdet (både manuella och synkade från andra appar)
    cand_res = await db.execute(
        select(Activity)
        .where(
            Activity.activity_type == activity_type,
            Activity.started_at >= started_at - timedelta(hours=4),
            Activity.started_at <= synced_end + timedelta(minutes=60),
        )
        .order_by(Activity.created_at.asc())
    )
    manual_matches: list[Activity] = []
    synced_overlaps: list[Activity] = []
    for cand in cand_res.scalars().all():
        if existing_synced is not None and cand.id == existing_synced.id:
            continue
        cand_end = cand.started_at + timedelta(minutes=cand.duration_min or 60)
        diff_sec = abs((cand.started_at - started_at).total_seconds())
        overlaps = cand.started_at < synced_end and cand_end > started_at

        if cand.external_id is None:
            if overlaps or diff_sec <= 3600:
                manual_matches.append(cand)
        else:
            if overlaps or diff_sec <= 900:
                synced_overlaps.append(cand)

    if existing_synced is not None:
        _merge_activity_into(
            existing_synced,
            started_at=started_at,
            duration_min=clamped_dur,
            intensity=intensity,
            note=note,
            distance_km=distance_km,
            avg_hr=avg_hr,
            max_hr=max_hr,
            calories_kcal=calories_kcal,
            steps=steps,
            replace_time=False,
        )
        for dup in [*synced_overlaps, *manual_matches]:
            if dup.external_id is not None:
                _merge_activity_into(
                    existing_synced,
                    started_at=dup.started_at,
                    duration_min=dup.duration_min or 60,
                    intensity=dup.intensity,
                    note=dup.note,
                    distance_km=float(dup.distance_km) if dup.distance_km is not None else None,
                    avg_hr=dup.avg_hr,
                    max_hr=dup.max_hr,
                    calories_kcal=dup.calories_kcal,
                    steps=dup.steps,
                    replace_time=False,
                )
            else:
                existing_synced.note = _pick_best_note(existing_synced.note, dup.note)
            existing_synced.meal_id = existing_synced.meal_id or dup.meal_id
            await db.delete(dup)
        return

    if synced_overlaps:
        # Samma pass finns redan synkat från en annan app i Health Connect -> slå ihop in i befintlig rad!
        primary = synced_overlaps[0]
        _merge_activity_into(
            primary,
            started_at=started_at,
            duration_min=clamped_dur,
            intensity=intensity,
            note=note,
            distance_km=distance_km,
            avg_hr=avg_hr,
            max_hr=max_hr,
            calories_kcal=calories_kcal,
            steps=steps,
            replace_time=False,
        )
        for extra in [*synced_overlaps[1:], *manual_matches]:
            if extra.external_id is not None:
                _merge_activity_into(
                    primary,
                    started_at=extra.started_at,
                    duration_min=extra.duration_min or 60,
                    intensity=extra.intensity,
                    note=extra.note,
                    distance_km=float(extra.distance_km) if extra.distance_km is not None else None,
                    avg_hr=extra.avg_hr,
                    max_hr=extra.max_hr,
                    calories_kcal=extra.calories_kcal,
                    steps=extra.steps,
                    replace_time=False,
                )
            else:
                primary.note = _pick_best_note(primary.note, extra.note)
            primary.meal_id = primary.meal_id or extra.meal_id
            await db.delete(extra)
        return

    if manual_matches:
        primary = manual_matches[0]
        _merge_activity_into(
            primary,
            started_at=started_at,
            duration_min=clamped_dur,
            intensity=intensity,
            note=note,
            distance_km=distance_km,
            avg_hr=avg_hr,
            max_hr=max_hr,
            calories_kcal=calories_kcal,
            steps=steps,
            replace_time=True,
        )
        primary.source = "sync"
        primary.external_id = safe_ext_id
        for extra in manual_matches[1:]:
            primary.meal_id = primary.meal_id or extra.meal_id
            primary.note = _pick_best_note(primary.note, extra.note)
            await db.delete(extra)
        return

    stmt = (
        pg_insert(Activity)
        .values(
            activity_type=activity_type,
            started_at=started_at,
            duration_min=clamped_dur,
            intensity=intensity,
            note=note,
            distance_km=Decimal(str(round(distance_km, 2))) if distance_km is not None else None,
            avg_hr=int(avg_hr) if avg_hr is not None else None,
            max_hr=int(max_hr) if max_hr is not None else None,
            calories_kcal=int(calories_kcal) if calories_kcal is not None else None,
            steps=int(steps) if steps is not None else None,
            source="sync",
            external_id=safe_ext_id,
        )
        .on_conflict_do_update(
            constraint="uq_activities_external",
            set_={
                "started_at": started_at,
                "duration_min": clamped_dur,
                "intensity": intensity,
                "distance_km": Decimal(str(round(distance_km, 2))) if distance_km is not None else None,
                "avg_hr": int(avg_hr) if avg_hr is not None else None,
                "max_hr": int(max_hr) if max_hr is not None else None,
                "calories_kcal": int(calories_kcal) if calories_kcal is not None else None,
                "steps": int(steps) if steps is not None else None,
            },
        )
    )
    await db.execute(stmt)


@router.post("/sync")
async def sync_health_data(
    body: HealthSyncRequest,
    _auth: WebhookAuthDep,
    db: AsyncSession = Depends(get_db),
) -> dict[str, int]:
    """
    Strukturerad batch-endpoint för Health Connect / Strava / klocksynk.
    Gör idempotent upsert på både workouts (activities) och metrics (health_metrics).
    """
    workouts_upserted = 0
    for w in body.workouts:
        await _upsert_synced_activity(
            db,
            activity_type=w.activity_type,
            started_at=w.started_at.astimezone(timezone.utc),
            duration_min=w.duration_min,
            intensity=w.intensity,
            note=w.note,
            distance_km=w.distance_km,
            avg_hr=w.avg_hr,
            max_hr=w.max_hr,
            calories_kcal=w.calories_kcal,
            steps=w.steps,
            external_id=f"{body.source}:{w.external_id}",
        )
        workouts_upserted += 1

    metrics_upserted = 0
    for m in body.metrics:
        p_start = m.period_start.astimezone(timezone.utc)
        p_end = m.period_end.astimezone(timezone.utc)
        if m.metric_type in ("steps_hourly", "hr_avg"):
            p_start = _hour_floor_utc(p_start)
            p_end = p_start + timedelta(hours=1)
        elif m.metric_type in ("steps_daily", "resting_hr", "sleep_hours"):
            p_start, p_end = _local_day_bounds_utc(p_start)

        await _upsert_health_metric(
            db,
            metric_type=m.metric_type,
            period_start=p_start,
            period_end=p_end,
            value=m.value,
            source=m.source or body.source,
            keep_max=m.metric_type in ("steps_hourly", "steps_daily"),
        )
        metrics_upserted += 1

    await db.commit()
    return {"workouts_upserted": workouts_upserted, "metrics_upserted": metrics_upserted}


@router.post("/webhook")
async def health_connect_webhook(
    _auth: WebhookAuthDep,
    payload: dict[str, Any] = Body(...),
    db: AsyncSession = Depends(get_db),
) -> dict[str, int]:
    """
    Flexibel webhook för Android Health Connect-bryggor (t.ex. HC Webhook, Tasker, Life Dashboard).
    Stödjer både HC Webhook-listor (steps, heart_rate, resting_heart_rate, sleep, exercise_sessions)
    och platta Tasker-JSON-objekt (steps_today, resting_hr, sleep_hours, hr).
    """
    now = datetime.now(timezone.utc)
    settings = get_settings()
    source = str(payload.get("source") or "health_connect")[:32]
    metrics_upserted = 0
    workouts_upserted = 0
    logger.info("HC webhook mottagen: keys=%s", list(payload.keys()))

    # 1. Heart rate samples -> timvis hr_avg + underlag för träningspass
    hr_samples: list[tuple[datetime, float]] = []
    raw_hr = payload.get("heart_rate") or payload.get("heartRate")
    if isinstance(raw_hr, list):
        hr_by_hour: dict[datetime, list[float]] = defaultdict(list)
        for item in raw_hr:
            if not isinstance(item, dict):
                continue
            ts = _parse_iso_dt(item.get("time") or item.get("timestamp") or item.get("start_time"))
            bpm = item.get("beats_per_minute") or item.get("bpm") or item.get("value")
            if ts is None or bpm is None:
                continue
            try:
                bpm_val = float(bpm)
            except (TypeError, ValueError):
                continue
            if 25 <= bpm_val <= 240:
                hr_samples.append((ts, bpm_val))
                hr_by_hour[_hour_floor_utc(ts)].append(bpm_val)

        for hour_dt, vals in hr_by_hour.items():
            avg_bpm = sum(vals) / len(vals)
            await _upsert_health_metric(
                db,
                metric_type="hr_avg",
                period_start=hour_dt,
                period_end=hour_dt + timedelta(hours=1),
                value=avg_bpm,
                source=source,
            )
            metrics_upserted += 1
    elif isinstance(payload.get("hr"), (int, float)):
        h_dt = _hour_floor_utc(_parse_iso_dt(payload.get("timestamp")) or now)
        await _upsert_health_metric(
            db,
            metric_type="hr_avg",
            period_start=h_dt,
            period_end=h_dt + timedelta(hours=1),
            value=float(payload["hr"]),
            source=source,
        )
        metrics_upserted += 1

    # 2. Resting heart rate -> resting_hr per lokalt dygn
    raw_rhr = payload.get("resting_heart_rate") or payload.get("restingHeartRate") or payload.get("resting_hr")
    if isinstance(raw_rhr, list):
        rhr_by_day: dict[datetime, tuple[datetime, float]] = {}
        for item in raw_rhr:
            if not isinstance(item, dict):
                continue
            ts = _parse_iso_dt(item.get("time") or item.get("start_time") or item.get("date")) or now
            bpm = item.get("beats_per_minute") or item.get("bpm") or item.get("value")
            if bpm is None:
                continue
            try:
                bpm_val = float(bpm)
            except (TypeError, ValueError):
                continue
            if 30 <= bpm_val <= 140:
                day_start, day_end = _local_day_bounds_utc(ts)
                rhr_by_day[day_start] = (day_end, bpm_val)
        for day_start, (day_end, bpm_val) in rhr_by_day.items():
            await _upsert_health_metric(
                db,
                metric_type="resting_hr",
                period_start=day_start,
                period_end=day_end,
                value=bpm_val,
                source=source,
            )
            metrics_upserted += 1
    elif isinstance(raw_rhr, (int, float)) and 30 <= float(raw_rhr) <= 140:
        day_start, day_end = _local_day_bounds_utc(_parse_iso_dt(payload.get("timestamp")) or now)
        await _upsert_health_metric(
            db,
            metric_type="resting_hr",
            period_start=day_start,
            period_end=day_end,
            value=float(raw_rhr),
            source=source,
        )
        metrics_upserted += 1

    # 3. Steps -> dagssummor (spann >= 20h eller > 90 min / midnatt-till-nu) enbart till steps_daily,
    #    kortare intervall (<= 90 min) till steps_hourly + upprullning till steps_daily.
    raw_steps = payload.get("steps")
    touched_hourly_days: set[tuple[datetime, datetime]] = set()
    if isinstance(raw_steps, list):
        steps_by_hour: dict[datetime, float] = defaultdict(float)
        daily_by_day: dict[datetime, tuple[datetime, float]] = {}

        for item in raw_steps:
            if not isinstance(item, dict):
                continue
            st = _parse_iso_dt(item.get("start_time") or item.get("startTime") or item.get("time"))
            et = _parse_iso_dt(item.get("end_time") or item.get("endTime"))
            cnt = item.get("count") if item.get("count") is not None else item.get("steps", item.get("value"))
            if st is None or cnt is None:
                continue
            try:
                cnt_val = float(cnt)
            except (TypeError, ValueError):
                continue
            if cnt_val <= 0:
                continue

            span_sec = (et - st).total_seconds() if (et is not None and et > st) else None
            local_st = st.astimezone(settings.tz)
            starts_at_midnight = local_st.hour == 0 and local_st.minute == 0 and local_st.second == 0
            is_daily_bucket = (
                (span_sec is not None and span_sec >= 20 * 3600)
                or (span_sec is not None and span_sec > 90 * 60)
                or (starts_at_midnight and span_sec is not None and span_sec >= 3600)
            )

            if is_daily_bucket:
                day_start, day_end = _local_day_bounds_utc(st)
                prev = daily_by_day.get(day_start)
                if prev is None or cnt_val > prev[1]:
                    daily_by_day[day_start] = (day_end, cnt_val)
            else:
                h_dt = _hour_floor_utc(st)
                steps_by_hour[h_dt] += cnt_val
                touched_hourly_days.add(_local_day_bounds_utc(st))

        for day_start, (day_end, total_steps) in daily_by_day.items():
            await _upsert_health_metric(
                db,
                metric_type="steps_daily",
                period_start=day_start,
                period_end=day_end,
                value=total_steps,
                source=source,
                keep_max=True,
            )
            if (day_start, day_end) not in touched_hourly_days:
                # Rensa ev. tidigare felsparat midnatts-steps_hourly från dagssumma
                await db.execute(
                    delete(HealthMetric).where(
                        HealthMetric.metric_type == "steps_hourly",
                        HealthMetric.period_start == day_start,
                    )
                )
            metrics_upserted += 1

        for hour_dt, total_steps in steps_by_hour.items():
            await _upsert_health_metric(
                db,
                metric_type="steps_hourly",
                period_start=hour_dt,
                period_end=hour_dt + timedelta(hours=1),
                value=total_steps,
                source=source,
                keep_max=True,
            )
            metrics_upserted += 1

        # Uppdatera steps_daily från summan av timstegen för dagar med riktiga timintervall
        for day_start, day_end in touched_hourly_days:
            hourly_sum_res = await db.execute(
                select(func.sum(HealthMetric.value)).where(
                    HealthMetric.metric_type == "steps_hourly",
                    HealthMetric.period_start >= day_start,
                    HealthMetric.period_start < day_end,
                )
            )
            hourly_sum = hourly_sum_res.scalar_one_or_none()
            if hourly_sum is not None and float(hourly_sum) > 0:
                await _upsert_health_metric(
                    db,
                    metric_type="steps_daily",
                    period_start=day_start,
                    period_end=day_end,
                    value=float(hourly_sum),
                    source=source,
                    keep_max=True,
                )
                metrics_upserted += 1
    elif isinstance(raw_steps, (int, float)) or isinstance(payload.get("steps_today"), (int, float)):
        step_val = float(payload.get("steps_today") if payload.get("steps_today") is not None else raw_steps)
        if step_val > 0:
            day_start, day_end = _local_day_bounds_utc(_parse_iso_dt(payload.get("timestamp")) or now)
            await _upsert_health_metric(
                db,
                metric_type="steps_daily",
                period_start=day_start,
                period_end=day_end,
                value=step_val,
                source=source,
                keep_max=True,
            )
            metrics_upserted += 1

    # 4. Sleep -> 1 rad per uppvakningsdatum (session_end_time -> lokalt datum) via UPSERT
    raw_sleep = payload.get("sleep") or payload.get("sleep_sessions") or payload.get("sleep_hours")
    if isinstance(raw_sleep, list):
        # Engångsrensning av eventuella felaktigt ihopsummade sömnrader (> 20 h)
        await db.execute(
            delete(HealthMetric).where(
                HealthMetric.metric_type == "sleep_hours",
                HealthMetric.value > Decimal("20"),
            )
        )
        sleep_by_day: dict[datetime, tuple[datetime, float]] = {}
        logged_bad_sleep = False
        for item in raw_sleep:
            if not isinstance(item, dict):
                continue
            et = _parse_iso_dt(item.get("session_end_time") or item.get("end_time") or item.get("endTime"))
            st = _parse_iso_dt(item.get("session_start_time") or item.get("start_time") or item.get("startTime"))
            ref_dt = et or st
            if ref_dt is None:
                if not logged_bad_sleep:
                    logger.info("HC sleep skipped (saknar session_end_time/end_time). Keys: %s", list(item.keys()))
                    logged_bad_sleep = True
                continue

            hours: float | None = None
            if item.get("duration_seconds") is not None:
                try:
                    sec = float(item["duration_seconds"])
                    if sec > 0:
                        hours = sec / 3600.0
                except (TypeError, ValueError):
                    pass
            if hours is None and item.get("duration_minutes") is not None:
                try:
                    mins = float(item["duration_minutes"])
                    if mins > 0:
                        hours = mins / 60.0
                except (TypeError, ValueError):
                    pass
            if hours is None:
                stages = item.get("stages")
                if isinstance(stages, list) and stages:
                    asleep_sec = 0.0
                    for sg in stages:
                        if not isinstance(sg, dict):
                            continue
                        stage_name = str(sg.get("stage") or "").strip().upper()
                        if stage_name in AWAKE_SLEEP_STAGES:
                            continue
                        if sg.get("duration_seconds") is not None:
                            try:
                                asleep_sec += max(0.0, float(sg["duration_seconds"]))
                                continue
                            except (TypeError, ValueError):
                                pass
                        s_st = _parse_iso_dt(sg.get("start_time") or sg.get("startTime"))
                        s_et = _parse_iso_dt(sg.get("end_time") or sg.get("endTime"))
                        if s_st and s_et and s_et > s_st:
                            asleep_sec += (s_et - s_st).total_seconds()
                    if asleep_sec > 0:
                        hours = asleep_sec / 3600.0
            if hours is None and st and et and et > st:
                hours = (et - st).total_seconds() / 3600.0

            if hours is not None and 0.2 <= hours <= 20.0:
                day_start, day_end = _local_day_bounds_utc(ref_dt)
                prev = sleep_by_day.get(day_start)
                if prev is None or hours > prev[1]:
                    sleep_by_day[day_start] = (day_end, hours)

        for day_start, (day_end, total_h) in sleep_by_day.items():
            await _upsert_health_metric(
                db,
                metric_type="sleep_hours",
                period_start=day_start,
                period_end=day_end,
                value=round(total_h, 2),
                source=source,
                keep_max=False,
            )
            metrics_upserted += 1
    elif isinstance(raw_sleep, (int, float)) and 0.2 <= float(raw_sleep) <= 20.0:
        day_start, day_end = _local_day_bounds_utc(_parse_iso_dt(payload.get("timestamp")) or now)
        await _upsert_health_metric(
            db,
            metric_type="sleep_hours",
            period_start=day_start,
            period_end=day_end,
            value=round(float(raw_sleep), 2),
            source=source,
            keep_max=False,
        )
        metrics_upserted += 1

    # 5. Exercise sessions / workouts -> tolerant för HC Webhook v1.9.34 + ±20 min dubblettskydd
    raw_sessions = (
        payload.get("exercise_sessions")
        or payload.get("exercises")
        or payload.get("exercise")
        or payload.get("workouts")
        or []
    )
    if isinstance(raw_sessions, list):
        skipped_exercises = 0
        logged_sample_keys = False
        for item in raw_sessions:
            if not isinstance(item, dict):
                continue

            st = _parse_iso_dt(
                item.get("start_time")
                or item.get("session_start_time")
                or item.get("startTime")
                or item.get("started_at")
                or item.get("start")
                or item.get("time")
            )
            et = _parse_iso_dt(
                item.get("end_time")
                or item.get("session_end_time")
                or item.get("endTime")
                or item.get("ended_at")
                or item.get("end")
            )

            dur_sec: float | None = None
            if item.get("duration_seconds") is not None:
                try:
                    dur_sec = float(item["duration_seconds"])
                except (TypeError, ValueError):
                    pass
            elif item.get("duration_min") is not None:
                try:
                    dur_sec = float(item["duration_min"]) * 60.0
                except (TypeError, ValueError):
                    pass
            elif item.get("duration_minutes") is not None:
                try:
                    dur_sec = float(item["duration_minutes"]) * 60.0
                except (TypeError, ValueError):
                    pass

            if st is None and et is not None:
                st = et - timedelta(seconds=dur_sec if (dur_sec and dur_sec > 0) else 1800)

            if st is None:
                skipped_exercises += 1
                if not logged_sample_keys:
                    logger.info(
                        "HC exercise sample keys (ej parsad): %s | sample=%s",
                        list(item.keys()),
                        str(item)[:300],
                    )
                    logged_sample_keys = True
                continue

            if dur_sec is not None and dur_sec > 0:
                dur_min = max(1, int(round(dur_sec / 60.0)))
            elif et and et > st:
                dur_min = max(1, int(round((et - st).total_seconds() / 60.0)))
            else:
                dur_min = 30

            title_note = item.get("title") or item.get("note") or item.get("name")
            raw_type = (
                item.get("exercise_type")
                if item.get("exercise_type") is not None
                else item.get("type", item.get("activity_type"))
            )
            act_type = _map_hc_activity_type(raw_type, title_hint=title_note)

            avg_hr_raw = item.get("avg_hr") or item.get("average_heart_rate") or item.get("avg_heart_rate")
            max_hr_raw = item.get("max_hr") or item.get("max_heart_rate")
            avg_hr = int(round(float(avg_hr_raw))) if avg_hr_raw is not None else None
            max_hr = int(round(float(max_hr_raw))) if max_hr_raw is not None else None
            session_end = et or (st + timedelta(minutes=dur_min))
            if (avg_hr is None or max_hr is None) and hr_samples:
                in_session = [bpm for ts, bpm in hr_samples if st <= ts <= session_end]
                if in_session:
                    if avg_hr is None:
                        avg_hr = int(round(sum(in_session) / len(in_session)))
                    if max_hr is None:
                        max_hr = int(round(max(in_session)))

            dist_km: float | None = None
            if item.get("distance_km") is not None:
                dist_km = float(item["distance_km"])
            elif item.get("distance_meters") is not None:
                dist_km = float(item["distance_meters"]) / 1000.0

            kcal = item.get("calories_kcal") or item.get("active_calories_kcal") or item.get("calories")
            kcal_int = int(round(float(kcal))) if kcal is not None else None
            steps_val = int(round(float(item["steps"]))) if item.get("steps") is not None else None

            meta = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
            raw_ext = (
                item.get("record_id")
                or item.get("id")
                or item.get("external_id")
                or meta.get("id")
                or meta.get("client_id")
            )
            ext_id = f"{source}:{raw_ext}" if raw_ext else f"{source}:{act_type}:{int(st.timestamp())}"

            intensity = str(item.get("intensity") or _infer_intensity(avg_hr, act_type))
            if intensity not in ("low", "moderate", "high"):
                intensity = _infer_intensity(avg_hr, act_type)

            await _upsert_synced_activity(
                db,
                activity_type=act_type,
                started_at=st,
                duration_min=dur_min,
                intensity=intensity,
                note=str(title_note).strip()[:200] if title_note else None,
                distance_km=dist_km,
                avg_hr=avg_hr,
                max_hr=max_hr,
                calories_kcal=kcal_int,
                steps=steps_val,
                external_id=ext_id,
            )
            workouts_upserted += 1

        if skipped_exercises:
            logger.info(
                "HC webhook: %d/%d exercise_sessions hoppades över p.g.a. saknade fält",
                skipped_exercises,
                len(raw_sessions),
            )

    await deduplicate_existing_activities(db)
    await db.commit()
    logger.info("HC webhook klart: workouts=%d, metrics=%d", workouts_upserted, metrics_upserted)
    return {"workouts_upserted": workouts_upserted, "metrics_upserted": metrics_upserted}


@router.get("/today", response_model=HealthTodayOut)
async def today_health_summary(
    _auth: AuthDep,
    db: AsyncSession = Depends(get_db),
) -> HealthTodayOut:
    """Returnerar dagens steg, nyliga steg (2h), vilopuls (+ avvikelse mot 14d-snitt), sömn och synktid."""
    now = datetime.now(timezone.utc)
    day_start, _day_end = _local_day_bounds_utc(now)

    stmt_steps = select(HealthMetric).where(
        HealthMetric.metric_type.in_(["steps_daily", "steps_hourly"]),
        HealthMetric.period_start >= day_start,
    )
    rows = list((await db.execute(stmt_steps)).scalars().all())
    daily_rows = [r for r in rows if r.metric_type == "steps_daily"]
    hourly_rows = [r for r in rows if r.metric_type == "steps_hourly"]

    steps_daily_val = int(max(float(r.value) for r in daily_rows)) if daily_rows else None
    steps_hourly_sum = int(sum(float(r.value) for r in hourly_rows)) if hourly_rows else None
    steps_today: int | None = None
    if steps_daily_val is not None and steps_hourly_sum is not None:
        steps_today = max(steps_daily_val, steps_hourly_sum)
    elif steps_daily_val is not None:
        steps_today = steps_daily_val
    elif steps_hourly_sum is not None:
        steps_today = steps_hourly_sum

    since_2h = now - timedelta(hours=2)
    stmt_2h = select(func.sum(HealthMetric.value)).where(
        HealthMetric.metric_type == "steps_hourly",
        HealthMetric.period_end >= since_2h,
        HealthMetric.period_start <= now,
    )
    s2h_val = (await db.execute(stmt_2h)).scalar_one_or_none()
    steps_last_2h = int(round(float(s2h_val))) if s2h_val is not None and float(s2h_val) > 0 else None

    # Vilopuls idag (eller senaste 36h) samt 14-dagars rullande baslinje
    stmt_rhr = (
        select(HealthMetric)
        .where(
            HealthMetric.metric_type == "resting_hr",
            HealthMetric.period_start >= now - timedelta(hours=36),
        )
        .order_by(HealthMetric.period_start.desc())
        .limit(1)
    )
    rhr_row = (await db.execute(stmt_rhr)).scalar_one_or_none()
    resting_hr = int(round(float(rhr_row.value))) if rhr_row else None

    baseline_since = day_start - timedelta(days=14)
    stmt_rhr_hist = select(HealthMetric.value).where(
        HealthMetric.metric_type == "resting_hr",
        HealthMetric.period_start >= baseline_since,
        HealthMetric.period_start < day_start,
    )
    hist_vals = [float(v) for v in (await db.execute(stmt_rhr_hist)).scalars().all()]
    resting_hr_baseline = round(sum(hist_vals) / len(hist_vals), 1) if len(hist_vals) >= 3 else None
    resting_hr_delta = (
        round(resting_hr - resting_hr_baseline, 1)
        if resting_hr is not None and resting_hr_baseline is not None
        else None
    )

    # Nattens sömn (uppvakningsdag = idag)
    stmt_sleep = (
        select(HealthMetric)
        .where(HealthMetric.metric_type == "sleep_hours", HealthMetric.period_start >= day_start)
        .order_by(HealthMetric.period_start.desc())
        .limit(1)
    )
    sleep_row = (await db.execute(stmt_sleep)).scalar_one_or_none()
    sleep_hours = round(float(sleep_row.value), 1) if sleep_row else None

    # Senaste puls (senaste 6h)
    stmt_hr = (
        select(HealthMetric)
        .where(HealthMetric.metric_type == "hr_avg", HealthMetric.period_start >= now - timedelta(hours=6))
        .order_by(HealthMetric.period_start.desc())
        .limit(1)
    )
    hr_row = (await db.execute(stmt_hr)).scalar_one_or_none()
    latest_hr = int(round(float(hr_row.value))) if hr_row else None

    # Senaste synktidpunkt
    last_metric_ts = (await db.execute(select(func.max(HealthMetric.created_at)))).scalar_one_or_none()
    last_act_ts = (
        await db.execute(select(func.max(Activity.created_at)).where(Activity.source == "sync"))
    ).scalar_one_or_none()
    last_sync_at = max((t for t in (last_metric_ts, last_act_ts) if t is not None), default=None)

    return HealthTodayOut(
        steps_today=steps_today,
        steps_last_2h=steps_last_2h,
        resting_hr=resting_hr,
        resting_hr_baseline=resting_hr_baseline,
        resting_hr_delta=resting_hr_delta,
        sleep_hours=sleep_hours,
        latest_hr=latest_hr,
        last_sync_at=last_sync_at,
    )


@ns_router.get("/current", response_model=NightscoutCurrentOut)
async def get_nightscout_current(
    _auth: AuthDep,
    db: AsyncSession = Depends(get_db),
) -> NightscoutCurrentOut:
    """Returnerar live-CGM, trendpil, ålder och aktivt insulin (IOB) / COB för topbaren."""
    settings = get_settings()
    ns = NightscoutClient()
    if not ns.is_configured:
        return NightscoutCurrentOut(
            configured=False,
            target_low=settings.target_bg_low,
            target_high=settings.target_bg_high,
        )

    now = datetime.now(timezone.utc)
    live = await build_live_diabetes_context(db, ns, now)
    bg = live.get("current_bg")
    age_min = bg["age_min"] if bg else None
    return NightscoutCurrentOut(
        configured=True,
        mmol=bg["mmol"] if bg else None,
        direction=bg["direction"] if bg else None,
        arrow=bg["arrow"] if bg else None,
        age_min=age_min,
        stale=bool(age_min is not None and age_min > 12),
        iob_u=live.get("iob_u"),
        cob_g=live.get("cob_g"),
        target_low=settings.target_bg_low,
        target_high=settings.target_bg_high,
    )
