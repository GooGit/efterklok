import asyncio
import math
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Activity, Correction, HealthMetric, Meal, PendingBolus
from app.services.nightscout import NightscoutClient

DEFAULT_PLACE_RADIUS_M = 150.0
EARTH_RADIUS_M = 6_371_000.0


def is_valid_coords(lat: float | None, lon: float | None) -> bool:
    if lat is None or lon is None:
        return False
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return False
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return False
    if abs(lat) < 1e-6 and abs(lon) < 1e-6:
        return False
    return True


def haversine_distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Beräknar avstånd i meter mellan två WGS84-koordinater."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2.0) ** 2
    return 2.0 * EARTH_RADIUS_M * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def bounding_box(lat: float, lon: float, radius_m: float) -> tuple[float, float, float, float]:
    """Returnerar (min_lat, max_lat, min_lon, max_lon) för snabb SQL-förfiltrering."""
    lat_delta = math.degrees(radius_m / EARTH_RADIUS_M)
    cos_lat = math.cos(math.radians(lat))
    if abs(cos_lat) < 1e-6:
        lon_delta = 180.0
    else:
        lon_delta = min(180.0, math.degrees(radius_m / (EARTH_RADIUS_M * abs(cos_lat))))
    return (
        max(-90.0, lat - lat_delta),
        min(90.0, lat + lat_delta),
        lon - lon_delta,
        lon + lon_delta,
    )


async def find_nearby_meals(
    db: AsyncSession,
    lat: float,
    lon: float,
    radius_m: float = DEFAULT_PLACE_RADIUS_M,
    *,
    evaluated_only: bool = False,
    limit: int = 15,
    exclude_meal_id: UUID | None = None,
) -> list[tuple[Meal, float]]:
    """Hittar tidigare måltider inom angiven radie (standard ~150 m), sorterade nyast först."""
    if not is_valid_coords(lat, lon) or radius_m <= 0:
        return []

    min_lat, max_lat, min_lon, max_lon = bounding_box(lat, lon, radius_m)
    stmt = select(Meal).where(
        Meal.lat.is_not(None),
        Meal.lon.is_not(None),
        Meal.lat >= min_lat,
        Meal.lat <= max_lat,
    )
    if max_lon - min_lon < 360.0:
        if min_lon < -180.0:
            stmt = stmt.where(or_(Meal.lon >= min_lon + 360.0, Meal.lon <= max_lon))
        elif max_lon > 180.0:
            stmt = stmt.where(or_(Meal.lon >= min_lon, Meal.lon <= max_lon - 360.0))
        else:
            stmt = stmt.where(Meal.lon >= min_lon, Meal.lon <= max_lon)

    if evaluated_only:
        stmt = stmt.where(Meal.eval_status.notin_(["pending", "incomplete_data"]))
    if exclude_meal_id is not None:
        stmt = stmt.where(Meal.id != exclude_meal_id)

    stmt = stmt.order_by(desc(Meal.eaten_at)).limit(max(limit * 4, 60))
    candidates = list((await db.execute(stmt)).scalars().all())

    results: list[tuple[Meal, float]] = []
    for m in candidates:
        if m.lat is None or m.lon is None:
            continue
        dist = haversine_distance_m(lat, lon, float(m.lat), float(m.lon))
        if dist <= radius_m:
            results.append((m, dist))
            if len(results) >= limit:
                break
    return results


def infer_place_label(nearby: list[tuple[Meal, float]]) -> str | None:
    """Returnerar senaste sparade platsnamnet (t.ex. restaurang) bland närliggande måltider."""
    for meal, _dist in nearby:
        if meal.place_label and meal.place_label.strip():
            return meal.place_label.strip()
    return None

ACTIVITY_LABELS = {
    "gym": "Gym",
    "walk": "Promenad",
    "cycling": "Cykling",
    "running": "Löpning",
    "other": "Annan träning",
}

CHAT_STOPWORDS = {
    # Swedish
    "jag", "ska", "äta", "hur", "mycket", "och", "långt", "innan", "ta", "insulin",
    "med", "på", "för", "till", "att", "det", "den", "som", "om", "vad", "har",
    "blir", "borde", "kan", "min", "mitt", "mina", "vid", "från", "ett", "en",
    "eller", "efter", "före", "när", "skall", "vill", "tänkte", "äter",
    # English
    "the", "and", "for", "with", "what", "should", "eat", "eating", "how", "much",
    "before", "after", "take", "have", "had", "this", "that", "about", "from",
    "into", "your", "some", "will", "would", "could", "can", "bolus", "dose",
    "units", "going", "want", "think", "meal", "food", "here", "last", "time",
}

SWEDISH_SUFFIXES = (
    "erna", "arna", "orna", "ande", "ende", "het", "ies", "ing", "en", "et", "ar", "er", "or", "na", "as", "es", "s"
)

SWEDISH_FOOD_PARTS = (
    "rulle", "tallrik", "sallad", "pizza", "pasta", "soppa", "gryta", "sås", "bröd",
    "burgare", "macka", "gratäng", "biff", "filé", "file", "stek", "korv", "bullar",
    "bulle", "kaka", "paj", "tårta", "låda", "wok", "wrap", "bowl", "toast", "smörgås",
    "kebab", "kyckling", "fläsk", "nötkött", "lax", "räkor", "kött", "fisk", "ost",
    "ris", "potatis", "nudlar",
)


def expand_swedish_keywords(query: str) -> tuple[list[str], list[str]]:
    """
    Extraherar grundord från frågan samt svenska böjningsstammar och sammansättningsdelar.
    Returnerar (base_words, all_expanded_terms).
    """
    raw_words = re.findall(r"[a-zA-ZåäöÅÄÖéàèüÉÀÈÜ0-9]+", query.lower())
    base_words = [w for w in dict.fromkeys(raw_words) if len(w) >= 3 and w not in CHAT_STOPWORDS][:8]

    expanded: list[str] = []

    def _add(term: str) -> None:
        if len(term) >= 4 and term not in expanded:
            expanded.append(term)

    for w in base_words:
        if w not in expanded:
            expanded.append(w)

        variants = [w]
        for suf in SWEDISH_SUFFIXES:
            if suf == "s" and w.endswith(("ss", "ås", "is", "os", "us")):
                continue
            if suf == "ies" and w.endswith("ies") and len(w) >= 5:
                stem = w[:-3] + "y"
                _add(stem)
                variants.append(stem)
                break
            if w.endswith(suf) and len(w) - len(suf) >= 4:
                stem = w[: -len(suf)]
                _add(stem)
                variants.append(stem)
                break

        for v in variants:
            for part in SWEDISH_FOOD_PARTS:
                if v.endswith(part) and len(v) - len(part) >= 4:
                    prefix = v[: -len(part)]
                    _add(prefix)
                    if prefix.endswith("s") and len(prefix) - 1 >= 4:
                        _add(prefix[:-1])
                    _add(part)
                if v.startswith(part) and len(v) - len(part) >= 4:
                    suffix_part = v[len(part) :]
                    _add(part)
                    _add(suffix_part)

    return base_words, expanded[:14]


def format_activity_label(activity_type: str) -> str:
    return ACTIVITY_LABELS.get(activity_type, activity_type.capitalize())


def format_correction_line(c: Correction, reference_time: datetime) -> str:
    diff_min = int(round((c.occurred_at - reference_time).total_seconds() / 60))
    amt_str = f"{int(c.amount)}" if float(c.amount).is_integer() else f"{float(c.amount):.1f}"
    kind_label = {"exercise": "Motion", "insulin": "Extra insulin", "carbs": "Snabba KH"}.get(c.kind, c.kind)
    note_txt = f" ({c.note})" if c.note else ""
    prefix = "+" if c.kind == "insulin" else ""
    return f"- t={diff_min:+} min: {kind_label} {prefix}{amt_str} {c.unit}{note_txt}"


def extract_prebolus_min(meal: Meal) -> int | None:
    """Returnerar första måltidsbolusens tajming i minuter relativt eaten_at (negativ = före maten)."""
    if meal.curve_data and isinstance(meal.curve_data, dict):
        doses = meal.curve_data.get("insulin") or []
        candidates = [d for d in doses if isinstance(d, dict) and isinstance(d.get("t"), (int, float)) and -30 <= d["t"] <= 15]
        if candidates:
            return int(candidates[0]["t"])

    if meal.logged_insulin_at is not None:
        return int(round((meal.logged_insulin_at - meal.eaten_at).total_seconds() / 60))
    return None


def _format_meal_line(m: Meal, tz, *, distance_m: float | None = None) -> str:
    local_dt = m.eaten_at.astimezone(tz).strftime("%Y-%m-%d %H:%M")
    ins_val = m.insulin_total_u if m.insulin_total_u is not None else m.logged_insulin_u
    ins_txt = f"{float(ins_val):.1f}E" if ins_val is not None else "?"

    prebolus = extract_prebolus_min(m)
    if prebolus is not None:
        timing_txt = f"pre-bolus:{prebolus}m" if prebolus < 0 else f"bolus:{prebolus:+}m"
    else:
        timing_txt = "bolustid:?"

    peak_txt = f"{float(m.bg_peak):.1f}(+{m.bg_peak_min}m)" if m.bg_peak is not None and m.bg_peak_min is not None else (
        f"{float(m.bg_peak):.1f}" if m.bg_peak is not None else "?"
    )
    nadir_txt = f"{float(m.bg_nadir):.1f}(+{m.bg_nadir_min}m)" if m.bg_nadir is not None and m.bg_nadir_min is not None else (
        f"{float(m.bg_nadir):.1f}" if m.bg_nadir is not None else "?"
    )
    tags_txt = ",".join((m.tags or [])[:6])
    place_parts: list[str] = []
    if m.place_label:
        place_parts.append(m.place_label)
    if distance_m is not None:
        place_parts.append(f"~{int(round(distance_m))}m")
    place_txt = f" | plats:{' '.join(place_parts)}" if place_parts else ""
    note_txt = f" | notering:{m.user_note}" if m.user_note else ""
    lesson_txt = m.ai_lesson or ""

    return (
        f"- ID:{m.id} | {local_dt} | {m.dish_name} ({m.carbs_g}g K, {m.fat_g}g F, {m.protein_g}g P, {m.absorption_speed})"
        f"{place_txt}{note_txt} | taggar:[{tags_txt}] | status:{m.eval_status} | insulin:{ins_txt} ({timing_txt}) "
        f"| topp:{peak_txt} | lägst:{nadir_txt} | lärdom: {lesson_txt}"
    )


def _format_activities_list(activities: list[Activity], reference_time: datetime, empty_msg: str) -> str:
    if not activities:
        return empty_msg
    act_lines: list[str] = []
    for a in activities:
        diff_min = int(round((a.started_at - reference_time).total_seconds() / 60))
        sign = "+" if diff_min >= 0 else ""
        label = format_activity_label(a.activity_type)
        extra = f", {a.note}" if a.note else ""
        act_lines.append(
            f"- {label} ({a.duration_min} min, intensitet: {a.intensity}{extra}) vid t={sign}{diff_min} min"
        )
    return "\n".join(act_lines)


async def get_history_context_for_vision(
    db: AsyncSession,
    reference_time: datetime,
    limit: int = 40,
    *,
    lat: float | None = None,
    lon: float | None = None,
    radius_m: float = DEFAULT_PLACE_RADIUS_M,
    exclude_meal_id: UUID | None = None,
) -> tuple[str, str]:
    """
    Hämtar:
    1. Tidigare analyserade måltider (med högsta prioritet för samma restaurang/plats inom ~150 m).
    2. Aktiviteter från de senaste 16 timmarna och kommande 6 timmarna.
    """
    settings = get_settings()
    tz = settings.tz

    nearby_eval: list[tuple[Meal, float]] = []
    if is_valid_coords(lat, lon):
        nearby_eval = await find_nearby_meals(
            db,
            float(lat),
            float(lon),
            radius_m=radius_m,
            evaluated_only=True,
            limit=15,
            exclude_meal_id=exclude_meal_id,
        )

    nearby_ids = {m.id for m, _d in nearby_eval}

    stmt_meals = (
        select(Meal)
        .where(Meal.eval_status.notin_(["pending", "incomplete_data"]))
        .order_by(desc(Meal.eaten_at))
        .limit(limit)
    )
    if exclude_meal_id is not None:
        stmt_meals = stmt_meals.where(Meal.id != exclude_meal_id)

    past_meals = [
        m for m in (await db.execute(stmt_meals)).scalars().all() if m.id not in nearby_ids
    ]

    sections: list[str] = []
    if nearby_eval:
        sections.append(
            f"Tidigare utvärderade måltider från SAMMA PLATS / RESTAURANG (inom ~{int(round(radius_m))} m):\n"
            + "\n".join(_format_meal_line(m, tz, distance_m=d) for m, d in nearby_eval)
        )
    if past_meals:
        header = "Övriga senaste analyserade måltider:\n" if nearby_eval else ""
        sections.append(header + "\n".join(_format_meal_line(m, tz) for m in past_meals))

    history_text = "\n\n".join(sections) if sections else "(Ingen analyserad måltidshistorik ännu.)"

    window_start = reference_time - timedelta(hours=16)
    window_end = reference_time + timedelta(hours=6)
    stmt_act = (
        select(Activity)
        .where(Activity.started_at >= window_start, Activity.started_at <= window_end)
        .order_by(Activity.started_at.asc())
    )
    activities = list((await db.execute(stmt_act)).scalars().all())
    activities_text = _format_activities_list(
        activities,
        reference_time,
        "(Inga andra aktiviteter registrerade senaste 16h eller kommande 6h.)",
    )

    return history_text, activities_text


async def get_chat_context(
    db: AsyncSession,
    query: str,
    reference_time: datetime,
    *,
    lat: float | None = None,
    lon: float | None = None,
    radius_m: float = DEFAULT_PLACE_RADIUS_M,
) -> tuple[str, str, str, int]:
    """
    Hämtar riktad + platsbaserad + generell måltidshistorik, aktiviteter samt korrigeringar inför chatt-fråga.
    Returnerar (meals_context, activities_text, corrections_text, direct_match_count).
    """
    settings = get_settings()
    tz = settings.tz

    base_words, terms = expand_swedish_keywords(query)

    matched_meals: list[Meal] = []
    if terms:
        tags_text = func.array_to_string(Meal.tags, " ")
        conditions = []
        for t in terms:
            pattern = f"%{t}%"
            conditions.append(Meal.dish_name.ilike(pattern))
            conditions.append(Meal.place_label.ilike(pattern))
            conditions.append(Meal.user_note.ilike(pattern))
            conditions.append(Meal.ai_lesson.ilike(pattern))
            conditions.append(tags_text.ilike(pattern))

        stmt_match = (
            select(Meal)
            .where(or_(*conditions))
            .order_by(desc(Meal.eaten_at))
            .limit(30)
        )
        candidates = list((await db.execute(stmt_match)).scalars().all())

        base_set = set(base_words)

        def _score_meal(m: Meal) -> tuple[int, datetime]:
            primary_blob = " ".join([
                m.dish_name or "",
                m.place_label or "",
                m.user_note or "",
                " ".join(m.tags or []),
            ]).lower()
            lesson_blob = (m.ai_lesson or "").lower()
            score = 0
            for t in terms:
                if t in primary_blob:
                    score += 3 if t in base_set else 2
                elif t in lesson_blob:
                    score += 1
            return (score, m.eaten_at)

        candidates.sort(key=_score_meal, reverse=True)
        matched_meals = candidates[:15]

    seen_ids = {m.id for m in matched_meals}

    nearby_eval: list[tuple[Meal, float]] = []
    if is_valid_coords(lat, lon):
        nearby_raw = await find_nearby_meals(
            db,
            float(lat),
            float(lon),
            radius_m=radius_m,
            evaluated_only=True,
            limit=10,
        )
        nearby_eval = [(m, d) for m, d in nearby_raw if m.id not in seen_ids]
        seen_ids.update(m.id for m, _d in nearby_eval)

    stmt_recent = (
        select(Meal)
        .where(Meal.eval_status.notin_(["pending", "incomplete_data"]))
        .order_by(desc(Meal.eaten_at))
        .limit(25)
    )
    recent_meals = [
        m for m in (await db.execute(stmt_recent)).scalars().all() if m.id not in seen_ids
    ]

    sections: list[str] = []
    if matched_meals:
        sections.append(
            "Direkt matchande måltider för frågan:\n"
            + "\n".join(_format_meal_line(m, tz) for m in matched_meals)
        )
    if nearby_eval:
        sections.append(
            f"Tidigare måltider från din nuvarande plats (inom ~{int(round(radius_m))} m):\n"
            + "\n".join(_format_meal_line(m, tz, distance_m=d) for m, d in nearby_eval)
        )
    if recent_meals:
        sections.append(
            "Senaste analyserade måltider:\n"
            + "\n".join(_format_meal_line(m, tz) for m in recent_meals)
        )
    meals_context = "\n\n".join(sections) if sections else "(Ingen måltidshistorik registrerad ännu.)"

    window_start = reference_time - timedelta(hours=24)
    window_end = reference_time + timedelta(hours=12)
    stmt_act = (
        select(Activity)
        .where(Activity.started_at >= window_start, Activity.started_at <= window_end)
        .order_by(Activity.started_at.asc())
    )
    activities = list((await db.execute(stmt_act)).scalars().all())
    activities_text = _format_activities_list(
        activities,
        reference_time,
        "(Inga aktiviteter registrerade senaste 24h eller kommande 12h.)",
    )

    corr_since = reference_time - timedelta(hours=4)
    stmt_corr = (
        select(Correction)
        .where(Correction.occurred_at >= corr_since, Correction.occurred_at <= reference_time)
        .order_by(desc(Correction.occurred_at))
    )
    corr_rows = list((await db.execute(stmt_corr)).scalars().all())
    corrections_text = (
        "\n".join(format_correction_line(c, reference_time) for c in corr_rows)
        if corr_rows
        else "(Inga korrigeringar loggade senaste 4h.)"
    )

    return meals_context, activities_text, corrections_text, len(matched_meals) + len(nearby_eval)


async def fetch_meals_by_ids(db: AsyncSession, raw_ids: list[str]) -> list[Meal]:
    valid_uuids: list[UUID] = []
    for item in raw_ids[:3]:
        try:
            valid_uuids.append(UUID(str(item).strip()))
        except ValueError:
            continue

    if not valid_uuids:
        return []

    stmt = select(Meal).where(Meal.id.in_(valid_uuids))
    res = await db.execute(stmt)
    return list(res.scalars().all())


async def find_fallback_meals_for_activity(
    db: AsyncSession,
    activity_type: str | None,
    limit: int = 3,
) -> list[Meal]:
    """Används som fallback om Gemini-API:t tillfälligt är onåbart."""
    if not activity_type or activity_type == "none":
        return []

    stmt = (
        select(Meal)
        .join(Activity, Activity.meal_id == Meal.id)
        .where(
            Activity.activity_type == activity_type,
            Meal.eval_status.notin_(["pending", "incomplete_data"]),
        )
        .order_by(desc(Meal.eaten_at))
        .limit(limit)
    )
    res = await db.execute(stmt)
    return list(res.scalars().all())


async def enrich_meals_curves_with_corrections(
    db: AsyncSession,
    meals: list[Meal],
) -> dict[UUID, dict[str, Any]]:
    """Berikar måltiders sparade curve_data med korrigeringar från Flik 4 inom 5h-fönstret."""
    meals_with_curve = [m for m in meals if m.curve_data]
    if not meals_with_curve:
        return {}

    min_start = min(m.eaten_at for m in meals_with_curve)
    max_end = max(m.eaten_at for m in meals_with_curve) + timedelta(hours=5)
    corr_stmt = (
        select(Correction)
        .where(Correction.occurred_at >= min_start, Correction.occurred_at <= max_end)
        .order_by(Correction.occurred_at.asc())
    )
    corr_rows = list((await db.execute(corr_stmt)).scalars().all())

    enriched: dict[UUID, dict[str, Any]] = {}
    for m in meals_with_curve:
        window_end = m.eaten_at + timedelta(hours=5)
        meal_corrs = [
            {
                "t": int(round((c.occurred_at - m.eaten_at).total_seconds() / 60)),
                "kind": c.kind,
                "amount": float(c.amount),
                "unit": c.unit,
                "note": c.note,
            }
            for c in corr_rows
            if m.eaten_at <= c.occurred_at <= window_end
        ]
        enriched[m.id] = {**m.curve_data, "corrections": meal_corrs}
    return enriched


def _linear_iob(units: float, age_min: float, dia_min: float = 240.0) -> float:
    if age_min < 0 or age_min >= dia_min or units <= 0:
        return 0.0
    return units * max(0.0, 1.0 - age_min / dia_min)


def _carb_window_min(absorption_speed: str | None) -> float:
    if absorption_speed == "fast":
        return 120.0
    if absorption_speed == "slow_fat_protein":
        return 240.0
    return 180.0


def compute_iob_and_cob(
    reference_time: datetime,
    ns_boluses: list[dict[str, Any]],
    dev_iob_info: dict[str, Any] | None,
    pending_boluses: list[PendingBolus],
    recent_meals: list[Meal],
    recent_corrections: list[Correction],
    tz: Any,
) -> dict[str, Any]:
    """
    Beräknar avduplicerat IOB, COB, boluslista och sammanfattningstext för senaste 4h.
    Förbolusar som redan synkats till Nightscout räknas ALDRIG dubbelt.
    """
    merged: list[dict[str, Any]] = []
    seen_ns_ids: set[str] = set()

    for b in ns_boluses:
        ns_id = str(b.get("ns_id") or "")
        if ns_id:
            seen_ns_ids.add(ns_id)
        ts = b.get("ts")
        if ts is None:
            ts = reference_time - timedelta(minutes=int(b.get("minutes_ago") or 0))
        merged.append(
            {
                "u": round(float(b["u"]), 2),
                "ts": ts,
                "minutes_ago": max(0, int(round((reference_time - ts).total_seconds() / 60))),
                "kind": b.get("kind") or "bolus",
                "notes": b.get("notes") or "",
                "ns_id": ns_id,
                "synced": True,
            }
        )

    def _already_recorded(ts: datetime, u: float, ns_id: str | None) -> bool:
        if ns_id and ns_id != "synced-no-id" and ns_id in seen_ns_ids:
            return True
        for item in merged:
            if abs((item["ts"] - ts).total_seconds()) <= 600 and abs(item["u"] - u) < 0.05:
                return True
        return False

    extra_unsynced: list[dict[str, Any]] = []

    def _add_local_dose(ts: datetime, u: float, kind: str, notes: str, ns_id: str | None, synced: bool) -> None:
        if u <= 0 or _already_recorded(ts, u, ns_id):
            return
        entry = {
            "u": round(float(u), 2),
            "ts": ts,
            "minutes_ago": max(0, int(round((reference_time - ts).total_seconds() / 60))),
            "kind": kind,
            "notes": notes,
            "ns_id": ns_id or "",
            "synced": synced,
        }
        merged.append(entry)
        if not synced:
            extra_unsynced.append(entry)

    for pb in pending_boluses:
        _add_local_dose(
            pb.given_at,
            float(pb.insulin_u),
            "prebolus",
            f"Väntande förbolus{f': {pb.note}' if pb.note else ''}",
            pb.ns_treatment_id,
            bool(pb.nightscout_synced),
        )

    for m in recent_meals:
        if m.logged_insulin_u is not None:
            ins_ts = m.logged_insulin_at or m.eaten_at
            _add_local_dose(
                ins_ts,
                float(m.logged_insulin_u),
                "bolus",
                f"Måltid: {m.dish_name}",
                m.ns_treatment_id,
                bool(m.ns_treatment_id),
            )

    for c in recent_corrections:
        if c.kind == "insulin":
            _add_local_dose(
                c.occurred_at,
                float(c.amount),
                "correction",
                c.note or "Korrigeringsinsulin",
                None,
                bool(c.nightscout_synced),
            )

    merged.sort(key=lambda item: item["minutes_ago"])

    if dev_iob_info is not None and dev_iob_info.get("age_min", 999) <= 15:
        extra_iob = sum(
            _linear_iob(d["u"], (reference_time - d["ts"]).total_seconds() / 60.0)
            for d in extra_unsynced
        )
        iob_u = round(float(dev_iob_info["iob_u"]) + extra_iob, 2)
        iob_source = "devicestatus + lokal" if extra_iob > 0 else f"devicestatus ({dev_iob_info['age_min']}m gammal)"
    else:
        total_iob = sum(
            _linear_iob(d["u"], (reference_time - d["ts"]).total_seconds() / 60.0)
            for d in merged
        )
        iob_u = round(total_iob, 2)
        iob_source = "beräknad 4h DIA" if merged else "inga aktiva doser"

    # COB + måltider senaste 4h
    total_cob = 0.0
    meal_carbs_lines: list[str] = []

    for m in recent_meals:
        if m.dish_name in ("Måltid (AI-analys väntar)", "Meal (AI analysis pending)"):
            continue
        elapsed_min = (reference_time - m.eaten_at).total_seconds() / 60.0
        window_min = _carb_window_min(m.absorption_speed)
        if 0 <= elapsed_min <= window_min and m.carbs_g > 0:
            total_cob += m.carbs_g * max(0.0, 1.0 - elapsed_min / window_min)
        ins_val = m.insulin_total_u if m.insulin_total_u is not None else m.logged_insulin_u
        ins_str = f", bolus {float(ins_val):.1f}E" if ins_val is not None else ""
        ago_min = int(round(elapsed_min))
        local_hhmm = m.eaten_at.astimezone(tz).strftime("%H:%M")
        meal_carbs_lines.append(
            f"- {local_hhmm} (för {ago_min} min sedan): {m.dish_name} "
            f"({m.carbs_g}g K, {m.fat_g}g F, {m.protein_g}g P, {m.absorption_speed}{ins_str})"
        )

    for c in recent_corrections:
        if c.kind == "carbs":
            elapsed_min = (reference_time - c.occurred_at).total_seconds() / 60.0
            if 0 <= elapsed_min <= 120.0:
                total_cob += float(c.amount) * max(0.0, 1.0 - elapsed_min / 120.0)

    cob_g = round(total_cob, 1)

    insulin_lines = [f"- Uppskattat/rapporterat IOB just nu: {iob_u} E ({iob_source})"]
    for b in merged:
        note = f" ({b['notes']})" if b.get("notes") else ""
        insulin_lines.append(f"- För {b['minutes_ago']} min sedan: {b['u']} E ({b['kind']}){note}")
    recent_insulin_text = "\n".join(insulin_lines)

    cob_lines = [f"- Uppskattat aktivt kolhydratupptag (COB) just nu: ca {cob_g} g"]
    if meal_carbs_lines:
        cob_lines.append("Måltider inom senaste 4 timmarna:")
        cob_lines.extend(meal_carbs_lines)
    else:
        cob_lines.append("(Inga andra måltider registrerade senaste 4h.)")
    recent_carbs_meals_text = "\n".join(cob_lines)

    public_boluses = [
        {
            "u": b["u"],
            "minutes_ago": b["minutes_ago"],
            "kind": b["kind"],
            "notes": b["notes"],
        }
        for b in merged
    ]

    return {
        "iob_u": iob_u,
        "iob_source": iob_source,
        "cob_g": cob_g,
        "recent_boluses": public_boluses,
        "recent_insulin_text": recent_insulin_text,
        "recent_carbs_meals_text": recent_carbs_meals_text,
    }


def compute_fpu(fat_g: int | float, protein_g: int | float) -> float:
    """Beräknar Fett-Protein-Enheter: (fett*9 + protein*4) / 100."""
    return round((float(fat_g or 0) * 9.0 + float(protein_g or 0) * 4.0) / 100.0, 1)


async def build_watch_health_context(
    db: AsyncSession,
    reference_time: datetime,
    tz: Any,
) -> str | None:
    """Sammanfattar klockdata (steg senaste 2h/idag, nattens sömn, vilopuls vs 14d-snitt) för AI-kontext."""
    local_now = reference_time.astimezone(tz)
    day_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    since_2h = reference_time - timedelta(hours=2)

    stmt_steps = select(HealthMetric).where(
        HealthMetric.metric_type.in_(["steps_daily", "steps_hourly"]),
        HealthMetric.period_start >= day_start,
    )
    step_rows = list((await db.execute(stmt_steps)).scalars().all())
    daily_vals = [float(r.value) for r in step_rows if r.metric_type == "steps_daily"]
    hourly_vals = [float(r.value) for r in step_rows if r.metric_type == "steps_hourly"]
    steps_today: int | None = None
    if daily_vals or hourly_vals:
        steps_today = int(round(max(max(daily_vals, default=0.0), sum(hourly_vals))))

    stmt_2h = select(func.sum(HealthMetric.value)).where(
        HealthMetric.metric_type == "steps_hourly",
        HealthMetric.period_end >= since_2h,
        HealthMetric.period_start <= reference_time,
    )
    s2h = (await db.execute(stmt_2h)).scalar_one_or_none()
    steps_2h = int(round(float(s2h))) if s2h is not None and float(s2h) > 0 else None

    stmt_sleep = (
        select(HealthMetric.value)
        .where(HealthMetric.metric_type == "sleep_hours", HealthMetric.period_start >= day_start)
        .order_by(desc(HealthMetric.period_start))
        .limit(1)
    )
    sleep_val = (await db.execute(stmt_sleep)).scalar_one_or_none()
    sleep_h = round(float(sleep_val), 1) if sleep_val is not None else None

    stmt_rhr = (
        select(HealthMetric.value)
        .where(
            HealthMetric.metric_type == "resting_hr",
            HealthMetric.period_start >= reference_time - timedelta(hours=36),
        )
        .order_by(desc(HealthMetric.period_start))
        .limit(1)
    )
    rhr_val = (await db.execute(stmt_rhr)).scalar_one_or_none()
    rhr = int(round(float(rhr_val))) if rhr_val is not None else None

    rhr_delta: float | None = None
    if rhr is not None:
        stmt_hist = select(HealthMetric.value).where(
            HealthMetric.metric_type == "resting_hr",
            HealthMetric.period_start >= day_start - timedelta(days=14),
            HealthMetric.period_start < day_start,
        )
        hist = [float(v) for v in (await db.execute(stmt_hist)).scalars().all()]
        if len(hist) >= 3:
            rhr_delta = round(rhr - (sum(hist) / len(hist)), 1)

    parts: list[str] = []
    if steps_2h is not None and steps_today is not None:
        parts.append(f"Steg senaste 2h: {steps_2h} (idag totalt: {steps_today})")
    elif steps_today is not None:
        parts.append(f"Steg idag: {steps_today}")
    if sleep_h is not None:
        sleep_note = " (kort sömn -> ev. lägre insulinkänslighet)" if sleep_h < 6.0 else ""
        parts.append(f"Sömn i natt: {sleep_h} h{sleep_note}")
    if rhr is not None:
        if rhr_delta is not None and abs(rhr_delta) >= 2.0:
            sign = "+" if rhr_delta > 0 else ""
            stress_note = " (förhöjd -> ev. stress/infektion/högre insulinresistens)" if rhr_delta >= 4.0 else ""
            parts.append(f"Vilopuls: {rhr} bpm ({sign}{rhr_delta} bpm mot 14d-snitt{stress_note})")
        else:
            parts.append(f"Vilopuls: {rhr} bpm")

    return " | ".join(parts) if parts else None


async def build_live_diabetes_context(
    db: AsyncSession,
    ns: NightscoutClient,
    reference_time: datetime,
) -> dict[str, Any]:
    """Hämtar live-CGM, IOB, COB, bolusar, klockdata och nyliga måltider inför chatt eller bildanalys."""
    settings = get_settings()
    tz = settings.tz
    since_4h = reference_time - timedelta(hours=4)
    until_window = reference_time + timedelta(minutes=15)

    current_bg, ns_boluses, dev_iob = await asyncio.gather(
        ns.fetch_latest_bg(),
        ns.fetch_recent_boluses(hours=4),
        ns.fetch_latest_iob(),
    )

    stmt_meals = (
        select(Meal)
        .where(Meal.eaten_at >= since_4h, Meal.eaten_at <= until_window)
        .order_by(desc(Meal.eaten_at))
    )
    stmt_pending = (
        select(PendingBolus)
        .where(
            PendingBolus.dismissed.is_(False),
            PendingBolus.given_at >= since_4h,
            PendingBolus.given_at <= until_window,
        )
        .order_by(desc(PendingBolus.given_at))
    )
    stmt_corr = (
        select(Correction)
        .where(Correction.occurred_at >= since_4h, Correction.occurred_at <= until_window)
        .order_by(desc(Correction.occurred_at))
    )

    recent_meals = list((await db.execute(stmt_meals)).scalars().all())
    pending_boluses = list((await db.execute(stmt_pending)).scalars().all())
    recent_corrections = list((await db.execute(stmt_corr)).scalars().all())
    watch_health_text = await build_watch_health_context(db, reference_time, tz)

    calc = compute_iob_and_cob(
        reference_time=reference_time,
        ns_boluses=ns_boluses,
        dev_iob_info=dev_iob,
        pending_boluses=pending_boluses,
        recent_meals=recent_meals,
        recent_corrections=recent_corrections,
        tz=tz,
    )

    if current_bg:
        arrow = f" {current_bg['arrow']}" if current_bg.get("arrow") else ""
        current_bg_text = f"{current_bg['mmol']} mmol/L{arrow} (för {current_bg['age_min']} min sedan)"
    else:
        current_bg_text = "Okänt (Nightscout ej nåbart)"

    watch_line = f"\nKlockdata (Pixel Watch / Health Connect): {watch_health_text}" if watch_health_text else ""
    live_summary = (
        f"Aktuellt blodsocker: {current_bg_text}\n"
        f"{calc['recent_insulin_text']}\n"
        f"{calc['recent_carbs_meals_text']}"
        f"{watch_line}"
    )

    return {
        "current_bg": current_bg,
        "current_bg_text": current_bg_text,
        "watch_health_text": watch_health_text,
        "live_summary_for_vision": live_summary,
        **calc,
    }
