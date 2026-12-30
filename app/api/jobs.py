import asyncio
import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import AuthDep
from app.config import get_settings
from app.database import get_db
from app.i18n import TIME_BUCKETS_BY_LOCALE, LocaleDep, tr
from app.jobs.nightly_eval import run_nightly_evaluation
from app.models import Activity, Correction, HealthMetric, InsightsCache, Meal
from app.schemas import InsightsOut, PatternInsightItem, TimeOfDayStat
from app.services.gemini_service import generate_pattern_insights
from app.services.history_service import (
    compute_fpu,
    extract_prebolus_min,
    format_activity_label,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/jobs", tags=["jobs"])

TIME_BUCKETS = (
    ("breakfast", "🌅 Frukost (05–10)"),
    ("lunch", "☀️ Lunch (10–15)"),
    ("dinner", "🍽️ Middag (15–21)"),
    ("evening", "🌙 Kväll (21–05)"),
)


def _classify_time_bucket(dt_utc: datetime, tz) -> str:
    h = dt_utc.astimezone(tz).hour
    if 5 <= h < 10:
        return "breakfast"
    if 10 <= h < 15:
        return "lunch"
    if 15 <= h < 21:
        return "dinner"
    return "evening"


def _row_to_insights_out(row: InsightsCache, *, cached: bool) -> InsightsOut:
    data = row.payload or {}
    patterns = [PatternInsightItem(**p) for p in data.get("patterns", []) if isinstance(p, dict)]
    stats = [TimeOfDayStat(**s) for s in data.get("time_of_day_stats", []) if isinstance(s, dict)]
    return InsightsOut(
        id=row.id,
        generated_at=row.generated_at,
        meals_analyzed=row.meals_analyzed,
        avg_tir_pct=row.avg_tir_pct,
        summary=str(data.get("summary") or ""),
        patterns=patterns,
        time_of_day_stats=stats,
        cached=cached,
    )


@router.post("/evaluate")
async def trigger_evaluation(
    _auth: AuthDep,
    locale: LocaleDep,
    db: AsyncSession = Depends(get_db),
) -> dict[str, int]:
    """Manual trigger for nightly evaluation + catch-up Nightscout sync."""
    return await run_nightly_evaluation(db, locale=locale)


@router.get("/insights/latest", response_model=InsightsOut | None)
async def get_latest_insights(
    _auth: AuthDep,
    db: AsyncSession = Depends(get_db),
) -> InsightsOut | None:
    """Returnerar senast cachade mönsteranalysen från databasen utan att anropa Gemini."""
    stmt = select(InsightsCache).order_by(desc(InsightsCache.generated_at)).limit(1)
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None:
        return None
    return _row_to_insights_out(row, cached=True)


@router.post("/insights", response_model=InsightsOut)
async def run_pattern_insights(
    _auth: AuthDep,
    locale: LocaleDep,
    db: AsyncSession = Depends(get_db),
) -> InsightsOut:
    """
    Runs cross-meal pattern analysis on the last ~30 evaluated meals, activities,
    corrections, and watch data, caching the result in insights_cache.
    """
    settings = get_settings()
    tz = settings.tz
    now = datetime.now(timezone.utc)
    buckets = TIME_BUCKETS_BY_LOCALE.get(locale, TIME_BUCKETS)

    stmt_meals = (
        select(Meal)
        .where(Meal.eval_status.notin_(["pending", "incomplete_data"]))
        .order_by(desc(Meal.eaten_at))
        .limit(30)
    )
    meals = list((await db.execute(stmt_meals)).scalars().all())
    if len(meals) < 3:
        raise HTTPException(
            status_code=400,
            detail=tr(
                locale,
                "Minst 3 utvärderade måltider behövs för att köra mönsteranalysen.",
                "At least 3 evaluated meals are required to run pattern insights.",
            ),
        )

    bucket_meals: dict[str, list[Meal]] = {b: [] for b, _ in buckets}
    for m in meals:
        bucket_meals[_classify_time_bucket(m.eaten_at, tz)].append(m)

    tod_stats: list[TimeOfDayStat] = []
    for key, label in buckets:
        grp = bucket_meals[key]
        if not grp:
            continue
        tirs = [m.tir_5h_pct for m in grp if m.tir_5h_pct is not None]
        tod_stats.append(
            TimeOfDayStat(
                bucket=key,
                label=label,
                total=len(grp),
                in_range=sum(1 for m in grp if m.eval_status == "in_range"),
                avg_tir_pct=int(round(sum(tirs) / len(tirs))) if tirs else None,
            )
        )

    all_tirs = [m.tir_5h_pct for m in meals if m.tir_5h_pct is not None]
    avg_tir_pct = int(round(sum(all_tirs) / len(all_tirs))) if all_tirs else None

    oldest_meal_ts = min(m.eaten_at for m in meals) - timedelta(hours=16)
    stmt_acts = (
        select(Activity)
        .where(Activity.started_at >= oldest_meal_ts)
        .order_by(desc(Activity.started_at))
        .limit(40)
    )
    activities = list((await db.execute(stmt_acts)).scalars().all())

    stmt_corrs = (
        select(Correction)
        .where(Correction.occurred_at >= oldest_meal_ts)
        .order_by(desc(Correction.occurred_at))
        .limit(40)
    )
    corrections = list((await db.execute(stmt_corrs)).scalars().all())

    stmt_health = (
        select(HealthMetric)
        .where(
            HealthMetric.metric_type.in_(["steps_daily", "resting_hr", "sleep_hours"]),
            HealthMetric.period_start >= now - timedelta(days=14),
        )
        .order_by(desc(HealthMetric.period_start))
        .limit(60)
    )
    health_rows = list((await db.execute(stmt_health)).scalars().all())

    meal_lines: list[str] = []
    for m in meals:
        local_dt = m.eaten_at.astimezone(tz)
        bucket = _classify_time_bucket(m.eaten_at, tz)
        fpu = compute_fpu(m.fat_g, m.protein_g)
        pre = extract_prebolus_min(m)
        pre_txt = f"{pre:+}m" if pre is not None else "?"
        ins = m.insulin_total_u if m.insulin_total_u is not None else m.logged_insulin_u
        ins_txt = f"{float(ins):.1f}E" if ins is not None else "?"
        steps_5h = (m.curve_data or {}).get("steps_5h") if isinstance(m.curve_data, dict) else None
        steps_txt = f" | steg5h:{steps_5h}" if steps_5h else ""
        place_txt = f" | plats:{m.place_label}" if m.place_label else ""
        meal_lines.append(
            f"- {local_dt.strftime('%Y-%m-%d %H:%M')} ({bucket}) | {m.dish_name}{place_txt} | "
            f"{m.carbs_g}g K, {m.fat_g}g F, {m.protein_g}g P (FPU {fpu}) | "
            f"insulin:{ins_txt} (bolus {pre_txt}) | status:{m.eval_status} | "
            f"TIR:{m.tir_5h_pct}% | topp:{m.bg_peak} (+{m.bg_peak_min}m) | "
            f"botten:{m.bg_nadir} (+{m.bg_nadir_min}m){steps_txt} | lärdom: {m.ai_lesson or '-'}"
        )

    act_lines = [
        f"- {a.started_at.astimezone(tz).strftime('%Y-%m-%d %H:%M')}: {format_activity_label(a.activity_type)} "
        f"({a.duration_min}m, {a.intensity}{f', snittpuls {a.avg_hr}' if a.avg_hr else ''})"
        for a in activities[:25]
    ]
    corr_lines = [
        f"- {c.occurred_at.astimezone(tz).strftime('%Y-%m-%d %H:%M')}: {c.kind} {c.amount} {c.unit}"
        f"{f' ({c.note})' if c.note else ''}"
        for c in corrections[:25]
    ]
    health_lines = [
        f"- {h.period_start.astimezone(tz).strftime('%Y-%m-%d')}: {h.metric_type}={float(h.value):.1f}"
        for h in health_rows[:30]
    ]
    tod_summary = "\n".join(
        f"- {s.label}: {s.in_range}/{s.total} in_range, snitt-TIR {s.avg_tir_pct}%"
        for s in tod_stats
    )

    prompt_parts = [
        f"Antal analyserade måltider: {len(meals)} | Genomsnittlig 5h TIR: {avg_tir_pct}%",
        "Fördelning per dygnsdel (svensk tid):\n" + (tod_summary or "(ingen)"),
        "Utvärderade måltider:\n" + "\n".join(meal_lines),
    ]
    if act_lines:
        prompt_parts.append("Aktiviteter under perioden:\n" + "\n".join(act_lines))
    if corr_lines:
        prompt_parts.append("Korrigeringar under perioden:\n" + "\n".join(corr_lines))
    if health_lines:
        prompt_parts.append("Klockdata senaste 14 dagarna (steg, vilopuls, sömn):\n" + "\n".join(health_lines))

    try:
        ai_res = await asyncio.to_thread(generate_pattern_insights, "\n\n".join(prompt_parts), locale=locale)
    except Exception as exc:
        logger.warning("Gemini-mönsteranalys misslyckades: %s", exc)
        raise HTTPException(
            status_code=503,
            detail=tr(
                locale,
                "Kunde inte köra mönsteranalysen just nu. Försök igen om en stund.",
                "Could not run pattern insights right now. Please try again shortly.",
            ),
        ) from exc

    payload = {
        "summary": ai_res.summary,
        "patterns": [p.model_dump() for p in ai_res.patterns],
        "time_of_day_stats": [s.model_dump() for s in tod_stats],
    }
    cache_row = InsightsCache(
        meals_analyzed=len(meals),
        avg_tir_pct=avg_tir_pct,
        payload=payload,
    )
    db.add(cache_row)
    await db.commit()
    await db.refresh(cache_row)

    return _row_to_insights_out(cache_row, cached=False)
