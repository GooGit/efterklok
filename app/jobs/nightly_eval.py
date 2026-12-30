import argparse
import asyncio
import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import AsyncSessionLocal
from app.models import Activity, Correction, HealthMetric, Meal, PendingBolus
from app.services.gemini_service import analyze_meal_image, evaluate_meal_outcome
from app.services.history_service import (
    format_activity_label,
    format_correction_line,
    get_history_context_for_vision,
)
from app.services.image_service import load_image_bytes
from app.services.nightscout import (
    NightscoutClient,
    NightscoutError,
    find_matching_insulin,
    has_matching_carbs,
    sync_meal_to_nightscout,
)

logger = logging.getLogger(__name__)

PENDING_VISION_PLACEHOLDER = "Måltid (AI-analys väntar)"
PENDING_VISION_PLACEHOLDERS = (
    "Måltid (AI-analys väntar)",
    "Meal (AI analysis pending)",
)


def pending_vision_placeholder(locale: str | None = None) -> str:
    return PENDING_VISION_PLACEHOLDERS[0] if locale == "sv" else PENDING_VISION_PLACEHOLDERS[1]


async def sync_unsynced_insulin(db: AsyncSession, ns: NightscoutClient) -> int:
    """Skickar upp lokalt sparade insulindoser som misslyckades mot Nightscout vid matbordet."""
    if not ns.is_configured:
        return 0

    stmt = (
        select(Meal)
        .where(Meal.logged_insulin_u.is_not(None), Meal.ns_treatment_id.is_(None))
        .order_by(Meal.logged_insulin_at.asc())
    )
    res = await db.execute(stmt)
    meals = list(res.scalars().all())

    synced = 0
    for meal in meals:
        given_at = meal.logged_insulin_at or meal.eaten_at
        try:
            ns_id, carbs_synced = await sync_meal_to_nightscout(
                ns,
                meal,
                float(meal.logged_insulin_u),
                given_at,
                check_existing=True,
            )
            meal.ns_treatment_id = ns_id or "synced-no-id"
            if carbs_synced:
                meal.ns_carbs_synced = True
            await db.commit()
            synced += 1
            logger.info("Synkade missad insulindos för måltid %s -> Nightscout %s", meal.id, meal.ns_treatment_id)
        except NightscoutError as exc:
            logger.warning("Kunde fortfarande inte synka insulin för måltid %s: %s", meal.id, exc)
            await db.rollback()

    since_pb = datetime.now(timezone.utc) - timedelta(hours=48)
    pb_stmt = (
        select(PendingBolus)
        .where(
            PendingBolus.nightscout_synced.is_(False),
            PendingBolus.dismissed.is_(False),
            PendingBolus.meal_id.is_(None),
            PendingBolus.given_at >= since_pb,
        )
        .order_by(PendingBolus.given_at.asc())
    )
    for pb in list((await db.execute(pb_stmt)).scalars().all()):
        try:
            existing = await ns.fetch_all_treatments(
                pb.given_at - timedelta(minutes=15),
                pb.given_at + timedelta(minutes=15),
                count=20,
                timeout=10.0,
            )
            matched = find_matching_insulin(existing, pb.given_at, float(pb.insulin_u))
            if matched:
                pb.ns_treatment_id = matched.get("ns_id") or "existing-in-ns"
            else:
                dish_label = f"Förbolus ({pb.note})" if pb.note else "Förbolus inför måltid"
                ns_id = await ns.post_bolus_treatment(
                    insulin_u=float(pb.insulin_u),
                    given_at=pb.given_at,
                    dish_name=dish_label,
                )
                pb.ns_treatment_id = ns_id or "synced-no-id"
            pb.nightscout_synced = True
            await db.commit()
            synced += 1
        except NightscoutError as exc:
            logger.warning("Kunde inte synka väntande förbolus %s: %s", pb.id, exc)
            await db.rollback()
    return synced


async def sync_missing_meal_carbs(db: AsyncSession, ns: NightscoutClient) -> int:
    """
    Kompletterar kolhydrater/makros till Nightscout för måltider senaste 48h
    där AI-analys nu finns (carbs_g > 0) men kolhydrater inte markerats som synkade.
    Kontrollerar alltid Nightscout först för att undvika dubbletter.
    """
    if not ns.is_configured:
        return 0

    since = datetime.now(timezone.utc) - timedelta(hours=48)
    stmt = (
        select(Meal)
        .where(
            Meal.eaten_at >= since,
            Meal.carbs_g > 0,
            Meal.ns_carbs_synced.is_(False),
            Meal.dish_name.notin_(PENDING_VISION_PLACEHOLDERS),
        )
        .order_by(Meal.eaten_at.asc())
    )
    meals = list((await db.execute(stmt)).scalars().all())

    synced = 0
    for meal in meals:
        ins_dt = meal.logged_insulin_at or meal.eaten_at
        min_dt = min(meal.eaten_at, ins_dt) - timedelta(minutes=20)
        max_dt = max(meal.eaten_at, ins_dt) + timedelta(minutes=20)
        try:
            existing = await ns.fetch_all_treatments(min_dt, max_dt, count=50, timeout=10.0)
            if has_matching_carbs(existing, meal.eaten_at) or has_matching_carbs(existing, ins_dt):
                meal.ns_carbs_synced = True
                await db.commit()
                continue

            await ns.post_carbs_treatment(
                carbs_g=meal.carbs_g,
                eaten_at=meal.eaten_at,
                note=meal.dish_name,
                fat_g=meal.fat_g if meal.fat_g > 0 else None,
                protein_g=meal.protein_g if meal.protein_g > 0 else None,
            )
            meal.ns_carbs_synced = True
            await db.commit()
            synced += 1
        except NightscoutError as exc:
            logger.warning("Kunde inte komplettera kolhydrater i Nightscout för måltid %s: %s", meal.id, exc)
            await db.rollback()
    return synced


async def sync_unsynced_corrections(db: AsyncSession, ns: NightscoutClient) -> int:
    """Synkar korrigeringar (extra insulin / godis) från senaste 48h som inte nått Nightscout."""
    if not ns.is_configured:
        return 0

    since = datetime.now(timezone.utc) - timedelta(hours=48)
    stmt = (
        select(Correction)
        .where(
            Correction.occurred_at >= since,
            Correction.sync_wanted.is_(True),
            Correction.nightscout_synced.is_(False),
            Correction.kind.in_(["insulin", "carbs"]),
        )
        .order_by(Correction.occurred_at.asc())
    )
    corrs = list((await db.execute(stmt)).scalars().all())

    synced = 0
    for c in corrs:
        try:
            existing = await ns.fetch_all_treatments(
                c.occurred_at - timedelta(minutes=15),
                c.occurred_at + timedelta(minutes=15),
                count=50,
                timeout=10.0,
            )
            if c.kind == "insulin":
                if not find_matching_insulin(existing, c.occurred_at, float(c.amount), window_min=10):
                    label = f"Korrigering ({c.note})" if c.note else "Korrigering"
                    await ns.post_bolus_treatment(
                        insulin_u=float(c.amount),
                        given_at=c.occurred_at,
                        dish_name=label,
                        event_type="Correction Bolus",
                    )
                    synced += 1
            elif c.kind == "carbs":
                if not has_matching_carbs(existing, c.occurred_at, window_min=10):
                    await ns.post_carbs_treatment(
                        carbs_g=float(c.amount),
                        eaten_at=c.occurred_at,
                        note=c.note,
                    )
                    synced += 1
            c.nightscout_synced = True
            await db.commit()
        except NightscoutError as exc:
            logger.warning("Kunde inte synka korrigering %s till Nightscout: %s", c.id, exc)
            await db.rollback()
    return synced


async def _recover_pending_vision(db: AsyncSession, meal: Meal, *, locale: str | None = None) -> bool:
    """Om Gemini var nere vid uppladdning, kör bildanalysen i efterhand."""
    if meal.dish_name not in PENDING_VISION_PLACEHOLDERS:
        return False

    all_paths = [meal.image_path, *(meal.extra_image_paths or [])]
    image_blobs = [b for p in all_paths if (b := load_image_bytes(p))]
    if not image_blobs:
        return False

    try:
        history_text, activities_text = await get_history_context_for_vision(
            db,
            meal.eaten_at,
            lat=meal.lat,
            lon=meal.lon,
            exclude_meal_id=meal.id,
        )
        vision = await asyncio.to_thread(
            analyze_meal_image,
            image_blobs,
            meal.user_note,
            "See activity list below",
            activities_text,
            history_text,
            "image/webp",
            None,
            None,
            None,
            meal.place_label,
            locale,
        )
        meal.dish_name = vision.dish_name
        meal.carbs_g = vision.carbs_g
        meal.fat_g = vision.fat_g
        meal.protein_g = vision.protein_g
        meal.absorption_speed = vision.absorption_speed
        meal.components = [c.model_dump() for c in (vision.components or [])]
        meal.tags = [t.lower().strip() for t in vision.tags]
        meal.initial_advice = vision.initial_advice
        await db.commit()
        return True
    except Exception as exc:
        logger.warning("Kunde inte återhämta bildanalys för måltid %s: %s", meal.id, exc)
        await db.rollback()
        return False


async def recover_all_pending_visions(db: AsyncSession, *, locale: str | None = None) -> int:
    """Kör bildanalys i efterhand för alla måltider som fastnade utan AI-analys (oavsett ålder)."""
    stmt = (
        select(Meal)
        .where(Meal.dish_name.in_(PENDING_VISION_PLACEHOLDERS))
        .order_by(Meal.eaten_at.asc())
    )
    meals = list((await db.execute(stmt)).scalars().all())
    recovered = 0
    for meal in meals:
        if await _recover_pending_vision(db, meal, locale=locale):
            recovered += 1
    return recovered


def _deduplicate_insulin(
    meal: Meal,
    ns_doses: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Slår ihop Nightscout-doser med lokalt loggad dos utan dubbletter."""
    merged = list(ns_doses)
    if meal.logged_insulin_u is None:
        return merged

    local_u = float(meal.logged_insulin_u)
    local_ts = meal.logged_insulin_at or meal.eaten_at

    already_present = False
    for d in merged:
        if meal.ns_treatment_id and d.get("ns_id") == meal.ns_treatment_id:
            already_present = True
            break
        diff_sec = abs((d["ts"] - local_ts).total_seconds())
        if diff_sec < 600 and abs(d["u"] - local_u) < 0.05:
            already_present = True
            break

    if not already_present:
        merged.append(
            {
                "ns_id": meal.ns_treatment_id or "local",
                "ts": local_ts,
                "u": round(local_u, 2),
                "kind": "bolus",
                "notes": "Efterklok (lokal)",
            }
        )
        merged.sort(key=lambda d: d["ts"])
    return merged


async def _evaluate_single_meal(
    db: AsyncSession,
    ns: NightscoutClient,
    meal: Meal,
    *,
    locale: str | None = None,
) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)

    await _recover_pending_vision(db, meal, locale=locale)

    window_start = meal.eaten_at - timedelta(minutes=30)
    window_end = meal.eaten_at + timedelta(minutes=305)
    insulin_end = meal.eaten_at + timedelta(minutes=270)

    try:
        entries = await ns.fetch_entries(window_start, window_end)
        ns_doses = await ns.fetch_treatments(window_start, insulin_end)
    except NightscoutError as exc:
        logger.warning("Nightscout-fel för måltid %s: %s", meal.id, exc)
        meal.eval_retries += 1
        if meal.eval_retries >= 10 and meal.eaten_at < now - timedelta(hours=48):
            meal.eval_status = "incomplete_data"
            meal.evaluated_at = now
        await db.commit()
        return "retry"

    cgm_points = [
        {
            "t": int(round((pt["ts"] - meal.eaten_at).total_seconds() / 60)),
            "v": pt["mmol"],
        }
        for pt in entries
    ]
    post_points = [pt for pt in cgm_points if 0 <= pt["t"] <= 300]

    if len(post_points) < 24:
        if meal.eaten_at < now - timedelta(hours=24):
            meal.eval_status = "incomplete_data"
            meal.evaluated_at = now
            await db.commit()
            return "incomplete_data"
        meal.eval_retries += 1
        await db.commit()
        return "waiting_data"

    # Beräkna nyckeltal
    start_candidates = [pt for pt in cgm_points if -15 <= pt["t"] <= 15]
    bg_start_pt = (
        min(start_candidates, key=lambda p: abs(p["t"]))
        if start_candidates
        else post_points[0]
    )
    peak_pt = max(post_points, key=lambda p: p["v"])
    nadir_pt = min(post_points, key=lambda p: p["v"])
    end_pt = min(post_points, key=lambda p: abs(p["t"] - 300))

    in_range_count = sum(
        1 for p in post_points if settings.target_bg_low <= p["v"] <= settings.target_bg_high
    )
    tir_pct = int(round(100 * in_range_count / len(post_points)))

    # Insulin
    doses = _deduplicate_insulin(meal, ns_doses)
    insulin_curve = [
        {
            "t": int(round((d["ts"] - meal.eaten_at).total_seconds() / 60)),
            "u": d["u"],
            "kind": d["kind"],
            "ns_id": d["ns_id"],
        }
        for d in doses
    ]

    # Aktiviteter under fönstret samt tidigare samma dygn
    earlier_start = meal.eaten_at - timedelta(hours=16)
    act_stmt = (
        select(Activity)
        .where(Activity.started_at >= earlier_start, Activity.started_at <= window_end)
        .order_by(Activity.started_at.asc())
    )
    activities = list((await db.execute(act_stmt)).scalars().all())

    window_activities: list[dict[str, Any]] = []
    earlier_activities_txt: list[str] = []
    window_activities_txt: list[str] = []

    for act in activities:
        t_start = int(round((act.started_at - meal.eaten_at).total_seconds() / 60))
        t_end = t_start + act.duration_min
        label = format_activity_label(act.activity_type)
        hr_info = f", snittpuls {act.avg_hr}" if act.avg_hr else ""

        if t_end >= -30 and t_start <= 300:
            window_activities.append(
                {
                    "t_start": max(-30, t_start),
                    "t_end": min(300, t_end),
                    "type": act.activity_type,
                    "label": f"{label} ({act.duration_min}m)",
                    "avg_hr": act.avg_hr,
                }
            )
            window_activities_txt.append(
                f"- {label} ({act.duration_min} min, intensitet: {act.intensity}{hr_info}) "
                f"vid t={t_start:+}..{t_end:+} min"
            )
        elif t_end < -30:
            hours_before = round(abs(t_start) / 60, 1)
            earlier_activities_txt.append(
                f"- {label} ({act.duration_min} min, intensitet: {act.intensity}{hr_info}) "
                f"{hours_before}h före måltiden"
            )

    # Överlappande måltider (+1 min till +300 min)
    overlap_stmt = (
        select(Meal)
        .where(
            Meal.id != meal.id,
            Meal.eaten_at > meal.eaten_at,
            Meal.eaten_at <= meal.eaten_at + timedelta(minutes=300),
        )
        .order_by(Meal.eaten_at.asc())
    )
    overlaps = list((await db.execute(overlap_stmt)).scalars().all())
    overlap_data: list[dict[str, Any]] = []
    overlap_txt: list[str] = []
    overlap_ns_ids: dict[str, str] = {}
    for ov in overlaps:
        t_ov = int(round((ov.eaten_at - meal.eaten_at).total_seconds() / 60))
        ov_ins = float(ov.logged_insulin_u) if ov.logged_insulin_u is not None else None
        overlap_data.append(
            {
                "t": t_ov,
                "dish_name": ov.dish_name,
                "carbs_g": ov.carbs_g,
                "insulin_u": ov_ins,
            }
        )
        if ov.ns_treatment_id and ov.ns_treatment_id not in ("synced-no-id", "existing-in-ns"):
            overlap_ns_ids[ov.ns_treatment_id] = ov.dish_name
        ins_str = f", {ov_ins}E" if ov_ins is not None else ""
        overlap_txt.append(f"- t=+{t_ov} min: {ov.dish_name} ({ov.carbs_g}g K{ins_str})")

    def _find_overlap_for_dose(dose: dict[str, Any]) -> str | None:
        if dose.get("t", 0) <= 15:
            return None
        ns_id = str(dose.get("ns_id") or "")
        if ns_id and ns_id in overlap_ns_ids:
            return overlap_ns_ids[ns_id]
        for ov in overlap_data:
            if abs(dose["t"] - ov["t"]) <= 20:
                if ov["insulin_u"] is None or abs(float(dose["u"]) - float(ov["insulin_u"])) < 0.05 or ov["t"] >= 15:
                    return ov["dish_name"]
        return None

    for d in insulin_curve:
        ov_dish = _find_overlap_for_dose(d)
        if ov_dish:
            d["overlap_dish"] = ov_dish

    total_insulin = round(
        sum(d["u"] for d in insulin_curve if -30 <= d["t"] <= 240 and not d.get("overlap_dish")),
        2,
    )

    # Steg / hälsodata (om synkat)
    steps_stmt = select(HealthMetric).where(
        HealthMetric.metric_type == "steps_hourly",
        HealthMetric.period_start >= meal.eaten_at,
        HealthMetric.period_end <= meal.eaten_at + timedelta(minutes=300),
    )
    step_rows = list((await db.execute(steps_stmt)).scalars().all())
    steps_5h: int | None = int(sum(float(r.value) for r in step_rows)) if step_rows else None

    # Korrigeringar inom 5h-fönstret (Flik 4)
    corr_stmt = (
        select(Correction)
        .where(
            Correction.occurred_at >= meal.eaten_at,
            Correction.occurred_at <= meal.eaten_at + timedelta(minutes=300),
        )
        .order_by(Correction.occurred_at.asc())
    )
    corr_rows = list((await db.execute(corr_stmt)).scalars().all())
    corrections_data = [
        {
            "t": int(round((c.occurred_at - meal.eaten_at).total_seconds() / 60)),
            "kind": c.kind,
            "amount": float(c.amount),
            "unit": c.unit,
            "note": c.note,
        }
        for c in corr_rows
    ]
    corrections_txt = [format_correction_line(c, meal.eaten_at) for c in corr_rows]

    curve_data = {
        "target_low": settings.target_bg_low,
        "target_high": settings.target_bg_high,
        "cgm": cgm_points,
        "insulin": insulin_curve,
        "activities": window_activities,
        "overlapping_meals": overlap_data,
        "corrections": corrections_data,
        "steps_5h": steps_5h,
    }

    # Sammanfattad kurva var 30:e minut för Gemini-prompten
    sampled_curve = []
    for target_t in range(-30, 301, 30):
        nearest = min(cgm_points, key=lambda p: abs(p["t"] - target_t))
        if abs(nearest["t"] - target_t) <= 15:
            sampled_curve.append(f"{target_t}m:{nearest['v']}")

    insulin_lines = []
    for d in insulin_curve:
        ov_tag = f" [tillhör överlappande måltid: {d['overlap_dish']}]" if d.get("overlap_dish") else ""
        insulin_lines.append(f"- t={d['t']:+} min: {d['u']} E ({d['kind']}){ov_tag}")
    if not insulin_lines:
        insulin_lines = ["- Inget registrerat insulin"]
    first_bolus = next((d for d in insulin_curve if -30 <= d["t"] <= 15), None)
    if first_bolus is not None:
        t_bolus = first_bolus["t"]
        if t_bolus < 0:
            bolus_timing_line = f"Pre-bolus: {abs(t_bolus)} min före måltidsstart (t={t_bolus}m)"
        elif t_bolus == 0:
            bolus_timing_line = "Bolustajming: direkt vid måltidsstart (t=0m)"
        else:
            bolus_timing_line = f"Bolustajming: {t_bolus} min efter måltidsstart (t=+{t_bolus}m)"
    else:
        bolus_timing_line = "Bolustajming: ingen bolus registrerad nära måltidsstart"

    prompt_parts = [
        f"Måltid: {meal.dish_name} (Uppskattat: {meal.carbs_g}g K, {meal.fat_g}g F, {meal.protein_g}g P, profil: {meal.absorption_speed})",
        *( [f"Plats / restaurang: {meal.place_label}"] if meal.place_label else [] ),
        f"Notering: {meal.user_note or '(ingen)'}",
        bolus_timing_line,
        f"Blodsocker start (t=0): {bg_start_pt['v']} mmol/L",
        f"Högsta värde: {peak_pt['v']} mmol/L vid t=+{peak_pt['t']} min",
        f"Lägsta värde: {nadir_pt['v']} mmol/L vid t=+{nadir_pt['t']} min",
        f"Slutvärde (t=+300m): {end_pt['v']} mmol/L | Tid inom {settings.target_bg_low}-{settings.target_bg_high} mmol/L: {tir_pct}%",
        "Insulindoser:\n" + "\n".join(insulin_lines),
        "CGM-kurva (var 30:e min): " + ", ".join(sampled_curve),
    ]

    if window_activities_txt:
        prompt_parts.append("Aktiviteter under 5h-fönstret:\n" + "\n".join(window_activities_txt))
    if earlier_activities_txt:
        prompt_parts.append("Tidigare träning samma dygn:\n" + "\n".join(earlier_activities_txt))
    if overlap_txt:
        prompt_parts.append(
            "OBS - Överlappande måltider loggade inom 5h:\n" + "\n".join(overlap_txt)
        )
    if corrections_txt:
        prompt_parts.append(
            "Korrigeringar under 5h-fönstret (oplanerad motion / extra insulin / godis):\n"
            + "\n".join(corrections_txt)
        )
    if steps_5h is not None:
        prompt_parts.append(f"Steg under 5h efter måltiden: {steps_5h} steg")

    prompt_text = "\n".join(prompt_parts)

    try:
        eval_res = await asyncio.to_thread(evaluate_meal_outcome, prompt_text, locale=locale)
    except Exception as exc:
        logger.warning("Gemini-fel vid nattutvärdering av måltid %s: %s", meal.id, exc)
        meal.eval_retries += 1
        await db.commit()
        return "gemini_error"

    eval_status = eval_res.eval_status
    carb_corrs = [c for c in corrections_data if c["kind"] == "carbs"]
    total_carb_corr_g = sum(c["amount"] for c in carb_corrs)
    max_rescue_g = max(0, settings.max_rescue_carbs_in_range_g)
    significant_low_rescue = (
        len(carb_corrs) > 0
        if max_rescue_g == 0
        else (len(carb_corrs) > 1 or total_carb_corr_g > float(max_rescue_g))
    )
    down_corrs = [c for c in corrections_data if c["kind"] in ("insulin", "exercise")]

    if eval_status == "in_range":
        if significant_low_rescue and down_corrs:
            eval_status = "rollercoaster"
        elif significant_low_rescue:
            eval_status = "low"
        elif down_corrs:
            earliest_t = min(c["t"] for c in down_corrs)
            eval_status = "high_early" if earliest_t <= 120 else "late_rise"
    elif (
        eval_status in ("low", "high_early", "late_rise")
        and not down_corrs
        and not significant_low_rescue
        and nadir_pt["v"] >= settings.target_bg_low
        and peak_pt["v"] <= settings.target_bg_high
        and (eval_status == "low" or bool(overlap_data))
    ):
        eval_status = "in_range"

    meal.bg_start = Decimal(str(bg_start_pt["v"]))
    meal.bg_peak = Decimal(str(peak_pt["v"]))
    meal.bg_peak_min = peak_pt["t"]
    meal.bg_nadir = Decimal(str(nadir_pt["v"]))
    meal.bg_nadir_min = nadir_pt["t"]
    meal.bg_end = Decimal(str(end_pt["v"]))
    meal.tir_5h_pct = tir_pct
    meal.insulin_total_u = Decimal(str(total_insulin))
    meal.curve_data = curve_data
    meal.eval_status = eval_status
    meal.ai_lesson = eval_res.ai_lesson
    meal.evaluated_at = now

    await db.commit()
    return "evaluated"


async def reevaluate_meal(db: AsyncSession, meal: Meal, *, locale: str | None = None) -> str:
    """Re-evaluates a single meal against Nightscout, corrections, and Gemini."""
    ns = NightscoutClient()
    return await _evaluate_single_meal(db, ns, meal, locale=locale)


async def run_nightly_evaluation(db: AsyncSession, *, locale: str | None = None) -> dict[str, int]:
    """Recovers pending visions, catch-up syncs Nightscout, and evaluates meals >5h15m old."""
    ns = NightscoutClient()
    recovered_vision = await recover_all_pending_visions(db, locale=locale)
    synced_insulin = await sync_unsynced_insulin(db, ns)
    synced_carbs = await sync_missing_meal_carbs(db, ns)
    synced_corrections = await sync_unsynced_corrections(db, ns)

    cutoff = datetime.now(timezone.utc) - timedelta(hours=5, minutes=15)
    stmt = (
        select(Meal)
        .where(Meal.eval_status == "pending", Meal.eaten_at <= cutoff)
        .order_by(Meal.eaten_at.asc())
    )
    pending_meals = list((await db.execute(stmt)).scalars().all())

    stats = {
        "synced_insulin": synced_insulin,
        "synced_carbs": synced_carbs,
        "synced_corrections": synced_corrections,
        "recovered_vision": recovered_vision,
        "checked": len(pending_meals),
        "evaluated": 0,
        "incomplete_data": 0,
        "deferred": 0,
    }

    for meal in pending_meals:
        outcome = await _evaluate_single_meal(db, ns, meal, locale=locale)
        if outcome == "evaluated":
            stats["evaluated"] += 1
        elif outcome == "incomplete_data":
            stats["incomplete_data"] += 1
        else:
            stats["deferred"] += 1

    return stats


async def _run_once() -> None:
    async with AsyncSessionLocal() as db:
        stats = await run_nightly_evaluation(db)
        logger.info("Nattjobb klart: %s", stats)


async def _run_daemon(hour: int = 3, minute: int = 30) -> None:
    settings = get_settings()
    tz = settings.tz
    logger.info("Startar schemalagd utvärderings-worker (dagligen %02d:%02d %s)", hour, minute, settings.timezone)
    while True:
        now_local = datetime.now(tz)
        next_run = now_local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if next_run <= now_local:
            next_run += timedelta(days=1)
        sleep_sec = max(1.0, (next_run - now_local).total_seconds())
        logger.info("Nästa schemalagda körning: %s (om %.0f min)", next_run.isoformat(), sleep_sec / 60.0)
        await asyncio.sleep(sleep_sec)
        try:
            await _run_once()
        except Exception:
            logger.exception("Fel under schemalagd nattutvärdering")


async def main() -> None:
    parser = argparse.ArgumentParser(description="Efterklok nightly Nightscout & AI evaluation job")
    parser.add_argument("--daemon", action="store_true", help="Run continuously once per day at --hour:--minute")
    parser.add_argument("--hour", type=int, default=3, help="Local hour to run in daemon mode (default: 3)")
    parser.add_argument("--minute", type=int, default=30, help="Local minute to run in daemon mode (default: 30)")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if args.daemon:
        await _run_daemon(hour=args.hour, minute=args.minute)
    else:
        await _run_once()


if __name__ == "__main__":
    asyncio.run(main())
