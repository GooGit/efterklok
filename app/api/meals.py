import asyncio
import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy import desc, extract, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import AuthDep
from app.config import get_settings
from app.database import get_db
from app.i18n import LocaleDep, tr
from app.jobs.nightly_eval import pending_vision_placeholder, reevaluate_meal
from app.models import Activity, Correction, Meal, PendingBolus
from app.schemas import (
    LogInsulinRequest,
    LogInsulinResponse,
    MacrosOut,
    MealComponent,
    MealOut,
    MealUpdateRequest,
    PastMealRefOut,
)
from app.services.gemini_service import analyze_meal_image
from app.services.history_service import (
    DEFAULT_PLACE_RADIUS_M,
    bounding_box,
    build_live_diabetes_context,
    compute_fpu,
    enrich_meals_curves_with_corrections,
    fetch_meals_by_ids,
    find_fallback_meals_for_activity,
    find_nearby_meals,
    format_activity_label,
    get_history_context_for_vision,
    haversine_distance_m,
    infer_place_label,
    is_valid_coords,
)
from app.services.image_service import delete_image_file, extract_exif_gps, process_and_save_image
from app.services.nightscout import (
    NightscoutClient,
    NightscoutError,
    has_matching_carbs,
    sync_meal_to_nightscout,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/meals", tags=["meals"])


def to_past_ref(
    m: Meal,
    curve_data_override: dict | None = None,
    distance_m: int | None = None,
) -> PastMealRefOut:
    ins_val = m.insulin_total_u if m.insulin_total_u is not None else m.logged_insulin_u
    return PastMealRefOut(
        id=m.id,
        eaten_at=m.eaten_at,
        dish_name=m.dish_name,
        eval_status=m.eval_status,
        insulin_total_u=float(ins_val) if ins_val is not None else None,
        bg_peak=float(m.bg_peak) if m.bg_peak is not None else None,
        bg_peak_min=m.bg_peak_min,
        bg_nadir=float(m.bg_nadir) if m.bg_nadir is not None else None,
        bg_nadir_min=m.bg_nadir_min,
        ai_lesson=m.ai_lesson,
        curve_data=curve_data_override if curve_data_override is not None else m.curve_data,
        place_label=m.place_label,
        distance_m=distance_m,
    )


def _to_meal_out(
    m: Meal,
    similar: list[Meal] | None = None,
    curve_data_override: dict | None = None,
    similar_curve_overrides: dict[UUID, dict] | None = None,
    distance_m: int | None = None,
    similar_distances: dict[UUID, int] | None = None,
) -> MealOut:
    overrides = similar_curve_overrides or {}
    sim_dists = similar_distances or {}
    parsed_components: list[MealComponent] = []
    for item in (m.components or []):
        if isinstance(item, dict) and item.get("name"):
            try:
                parsed_components.append(MealComponent(**item))
            except Exception:
                continue

    return MealOut(
        id=m.id,
        eaten_at=m.eaten_at,
        image_url=f"/images/{m.image_path}",
        extra_image_urls=[f"/images/{p}" for p in (m.extra_image_paths or [])],
        user_note=m.user_note,
        lat=float(m.lat) if m.lat is not None else None,
        lon=float(m.lon) if m.lon is not None else None,
        place_label=m.place_label,
        distance_m=distance_m,
        dish_name=m.dish_name,
        macros=MacrosOut(
            carbs_g=m.carbs_g,
            fat_g=m.fat_g,
            protein_g=m.protein_g,
            absorption_speed=m.absorption_speed,
            fpu=compute_fpu(m.fat_g, m.protein_g),
        ),
        components=parsed_components,
        tags=m.tags or [],
        initial_advice=m.initial_advice,
        similar_past_meals=[
            to_past_ref(s, overrides.get(s.id), distance_m=sim_dists.get(s.id))
            for s in (similar or [])
        ],
        logged_insulin_u=float(m.logged_insulin_u) if m.logged_insulin_u is not None else None,
        logged_insulin_at=m.logged_insulin_at,
        ns_treatment_id=m.ns_treatment_id,
        eval_status=m.eval_status,
        bg_start=float(m.bg_start) if m.bg_start is not None else None,
        bg_peak=float(m.bg_peak) if m.bg_peak is not None else None,
        bg_peak_min=m.bg_peak_min,
        bg_nadir=float(m.bg_nadir) if m.bg_nadir is not None else None,
        bg_nadir_min=m.bg_nadir_min,
        bg_end=float(m.bg_end) if m.bg_end is not None else None,
        tir_5h_pct=m.tir_5h_pct,
        insulin_total_u=float(m.insulin_total_u) if m.insulin_total_u is not None else None,
        curve_data=curve_data_override if curve_data_override is not None else m.curve_data,
        ai_lesson=m.ai_lesson,
        evaluated_at=m.evaluated_at,
    )


def _parse_eaten_at(raw: str | None) -> datetime:
    if not raw or not raw.strip():
        return datetime.now(timezone.utc)
    try:
        dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Ogiltigt datumformat för eaten_at") from exc


@router.post("", response_model=MealOut, status_code=status.HTTP_201_CREATED)
async def create_meal(
    _auth: AuthDep,
    locale: LocaleDep,
    db: AsyncSession = Depends(get_db),
    images: list[UploadFile] | None = File(None),
    image: UploadFile | None = File(None),
    eaten_at: str | None = Form(None),
    user_note: str | None = Form(None),
    lat: float | None = Form(None),
    lon: float | None = Form(None),
    place_label: str | None = Form(None),
    chat_context: str | None = Form(None),
    activity_type: str = Form("none"),
    activity_offset_min: int | None = Form(None),
    activity_duration_min: int = Form(60),
) -> MealOut:
    uploads = list(images or [])
    if image is not None:
        uploads.insert(0, image)

    settings = get_settings()
    max_image_bytes = max(1, settings.max_upload_image_mb) * 1024 * 1024
    raw_files: list[bytes] = []
    for up in uploads[:3]:
        content = await up.read(max_image_bytes + 1)
        if len(content) > max_image_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=tr(
                    locale,
                    f"Bilden är för stor (max {settings.max_upload_image_mb} MB per bild)",
                    f"Image is too large (max {settings.max_upload_image_mb} MB per image)",
                ),
            )
        if content:
            raw_files.append(content)

    if not raw_files:
        raise HTTPException(status_code=400, detail=tr(locale, "Minst en bild krävs", "At least one image is required"))

    meal_time = _parse_eaten_at(eaten_at)
    clean_note = user_note.strip() if user_note and user_note.strip() else None
    clean_place_label = place_label.strip()[:120] if place_label and place_label.strip() else None
    clean_chat_context = chat_context.strip()[:3000] if chat_context and chat_context.strip() else None

    meal_lat: float | None = None
    meal_lon: float | None = None
    if is_valid_coords(lat, lon):
        meal_lat = round(float(lat), 6)
        meal_lon = round(float(lon), 6)
    else:
        for raw_bytes in raw_files:
            gps = await asyncio.to_thread(extract_exif_gps, raw_bytes)
            if gps is not None:
                meal_lat, meal_lon = gps
                break

    rel_paths: list[str] = []
    webp_blobs: list[bytes] = []
    try:
        for raw_bytes in raw_files:
            rel_path, webp_bytes = await asyncio.to_thread(process_and_save_image, raw_bytes, meal_time)
            rel_paths.append(rel_path)
            webp_blobs.append(webp_bytes)
    except Exception as exc:
        logger.warning("Ogiltig måltidsbild vid uppladdning: %s", exc)
        for p in rel_paths:
            delete_image_file(p)
        raise HTTPException(status_code=400, detail=tr(locale, "Ogiltig eller skadad bildfil", "Invalid or corrupted image file")) from exc

    planned_text = "Ingen"
    if activity_type and activity_type != "none":
        offset = activity_offset_min or 0
        offset_label = "Nu" if offset == 0 else f"+{offset} min"
        planned_text = f"{format_activity_label(activity_type)} ({activity_duration_min} min, start {offset_label})"

    ns = NightscoutClient()
    (history_text, activities_text), live_ctx = await asyncio.gather(
        get_history_context_for_vision(db, meal_time, lat=meal_lat, lon=meal_lon),
        build_live_diabetes_context(db, ns, meal_time),
    )

    nearby_all: list[tuple[Meal, float]] = []
    nearby_distances: dict[UUID, int] = {}
    if meal_lat is not None and meal_lon is not None:
        nearby_all = await find_nearby_meals(
            db, meal_lat, meal_lon, radius_m=DEFAULT_PLACE_RADIUS_M, evaluated_only=False, limit=15
        )
        nearby_distances = {m.id: int(round(d)) for m, d in nearby_all}
        if not clean_place_label:
            clean_place_label = infer_place_label(nearby_all)

    # Hämta ev. väntande förbolus (från "Fråga Efterklok") INNAN bildanalysen så Gemini vet att dosen redan är tagen
    pb_stmt = (
        select(PendingBolus)
        .where(
            PendingBolus.meal_id.is_(None),
            PendingBolus.dismissed.is_(False),
            PendingBolus.given_at >= meal_time - timedelta(minutes=90),
            PendingBolus.given_at <= meal_time + timedelta(minutes=15),
        )
        .order_by(desc(PendingBolus.given_at))
        .limit(1)
    )
    pending_pb = (await db.execute(pb_stmt)).scalar_one_or_none()
    linked_prebolus_text: str | None = None
    if pending_pb is not None:
        settings = get_settings()
        pb_local = pending_pb.given_at.astimezone(settings.tz).strftime("%H:%M")
        ago_min = max(0, int(round((meal_time - pending_pb.given_at).total_seconds() / 60)))
        pb_note = f" (notering: {pending_pb.note})" if pending_pb.note else ""
        linked_prebolus_text = f"{float(pending_pb.insulin_u):.1f} E tagen kl {pb_local} ({ago_min} min före måltid){pb_note}"

    similar_meals: list[Meal] = []
    try:
        vision = await asyncio.to_thread(
            analyze_meal_image,
            webp_blobs,
            clean_note,
            planned_text,
            activities_text,
            history_text,
            "image/webp",
            live_ctx["live_summary_for_vision"],
            clean_chat_context,
            linked_prebolus_text,
            clean_place_label,
            locale,
        )
        dish_name = vision.dish_name
        carbs_g = vision.carbs_g
        fat_g = vision.fat_g
        protein_g = vision.protein_g
        absorption_speed = vision.absorption_speed
        components = [c.model_dump() for c in (vision.components or [])]
        tags = [t.lower().strip() for t in vision.tags if t.strip()]
        initial_advice = vision.initial_advice
        similar_meals = await fetch_meals_by_ids(db, vision.matched_meal_ids)
        matched_ids = [m.id for m in similar_meals]
    except Exception as exc:
        logger.warning("Gemini-analys misslyckades vid uppladdning, sparar fallback: %s", exc)
        dish_name = pending_vision_placeholder(locale)
        carbs_g = 0
        fat_g = 0
        protein_g = 0
        absorption_speed = "medium"
        components = []
        tags = []
        initial_advice = tr(
            locale,
            "Bilden är sparad. AI-analysen var tillfälligt onåbar och körs automatiskt i natt.",
            "Photo saved. The AI service was temporarily unreachable and will retry automatically tonight.",
        )
        matched_ids = []
        nearby_eval_fallback = [
            m for m, _d in nearby_all if m.eval_status not in ("pending", "incomplete_data")
        ][:3]
        similar_meals = nearby_eval_fallback or await find_fallback_meals_for_activity(db, activity_type)

    meal = Meal(
        eaten_at=meal_time,
        image_path=rel_paths[0],
        extra_image_paths=rel_paths[1:],
        user_note=clean_note,
        lat=meal_lat,
        lon=meal_lon,
        place_label=clean_place_label,
        dish_name=dish_name,
        carbs_g=carbs_g,
        fat_g=fat_g,
        protein_g=protein_g,
        absorption_speed=absorption_speed,
        components=components,
        tags=tags,
        initial_advice=initial_advice,
        matched_meal_ids=matched_ids,
    )
    db.add(meal)
    await db.flush()

    if activity_type and activity_type != "none":
        act_start = meal_time + timedelta(minutes=activity_offset_min or 0)
        act = Activity(
            activity_type=activity_type,
            started_at=act_start,
            duration_min=activity_duration_min,
            intensity="moderate",
            source="meal_quick",
            meal_id=meal.id,
        )
        db.add(act)

    # Koppla den väntande förbolusen som hämtades ovan
    if pending_pb is not None:
        meal.logged_insulin_u = pending_pb.insulin_u
        meal.logged_insulin_at = pending_pb.given_at
        meal.ns_treatment_id = pending_pb.ns_treatment_id
        pending_pb.meal_id = meal.id

        if ns.is_configured:
            if not pending_pb.nightscout_synced:
                try:
                    ns_id, carbs_synced = await sync_meal_to_nightscout(
                        ns,
                        meal,
                        float(pending_pb.insulin_u),
                        pending_pb.given_at,
                        check_existing=True,
                    )
                    meal.ns_treatment_id = ns_id or "synced-no-id"
                    meal.ns_carbs_synced = carbs_synced
                    pending_pb.ns_treatment_id = meal.ns_treatment_id
                    pending_pb.nightscout_synced = True
                except NightscoutError as exc:
                    logger.warning("Kunde inte synka kopplad förbolus/makros till Nightscout: %s", exc)
            elif meal.carbs_g > 0:
                try:
                    existing = await ns.fetch_all_treatments(
                        meal.eaten_at - timedelta(minutes=15),
                        meal.eaten_at + timedelta(minutes=15),
                        count=30,
                        timeout=10.0,
                    )
                    if has_matching_carbs(existing, meal.eaten_at):
                        meal.ns_carbs_synced = True
                    else:
                        await ns.post_carbs_treatment(
                            carbs_g=meal.carbs_g,
                            eaten_at=meal.eaten_at,
                            note=meal.dish_name,
                            fat_g=meal.fat_g if meal.fat_g > 0 else None,
                            protein_g=meal.protein_g if meal.protein_g > 0 else None,
                        )
                        meal.ns_carbs_synced = True
                except NightscoutError as exc:
                    logger.warning("Kunde inte komplettera kolhydrater vid kopplad förbolus: %s", exc)

    similar_curve_overrides = await enrich_meals_curves_with_corrections(db, similar_meals)
    await db.commit()
    await db.refresh(meal)
    return _to_meal_out(
        meal,
        similar_meals,
        similar_curve_overrides=similar_curve_overrides,
        similar_distances=nearby_distances,
    )


@router.post("/{meal_id}/insulin", response_model=LogInsulinResponse)
async def log_meal_insulin(
    meal_id: UUID,
    body: LogInsulinRequest,
    _auth: AuthDep,
    locale: LocaleDep,
    db: AsyncSession = Depends(get_db),
) -> LogInsulinResponse:
    meal = await db.get(Meal, meal_id)
    if not meal:
        raise HTTPException(status_code=404, detail=tr(locale, "Måltiden hittades inte", "Meal not found"))

    given_at = body.given_at or datetime.now(timezone.utc)
    meal.logged_insulin_u = Decimal(str(round(body.insulin_u, 2)))
    meal.logged_insulin_at = given_at
    meal.ns_treatment_id = None

    ns = NightscoutClient()
    synced = False
    message = tr(
        locale,
        "Sparat lokalt – synkas till Nightscout automatiskt.",
        "Saved locally — will sync to Nightscout automatically.",
    )

    if ns.is_configured:
        try:
            ns_id, carbs_synced = await sync_meal_to_nightscout(ns, meal, body.insulin_u, given_at)
            meal.ns_treatment_id = ns_id or "synced-no-id"
            meal.ns_carbs_synced = carbs_synced
            synced = True
            message = tr(
                locale,
                f"Skickat {body.insulin_u} E till Nightscout.",
                f"Sent {body.insulin_u} U to Nightscout.",
            )
        except NightscoutError as exc:
            logger.warning("Nightscout otillgänglig vid dosloggning: %s", exc)
            message = tr(
                locale,
                "Nightscout svarade inte – dosen sparades lokalt och synkas i natt.",
                "Nightscout unreachable — dose saved locally and will sync tonight.",
            )

    await db.commit()
    return LogInsulinResponse(
        meal_id=meal.id,
        logged_insulin_u=float(meal.logged_insulin_u),
        logged_insulin_at=given_at,
        ns_treatment_id=meal.ns_treatment_id,
        synced_to_nightscout=synced,
        message=message,
    )


@router.get("", response_model=list[MealOut])
async def list_meals(
    _auth: AuthDep,
    db: AsyncSession = Depends(get_db),
    filter_by: str = Query("all", alias="filter"),
    time_of_day: str = Query("all"),
    q: str | None = Query(None),
    lat: float | None = Query(None, ge=-90.0, le=90.0),
    lon: float | None = Query(None, ge=-180.0, le=180.0),
    radius_m: float = Query(DEFAULT_PLACE_RADIUS_M, ge=25.0, le=5000.0),
    limit: int = Query(30, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> list[MealOut]:
    settings = get_settings()
    stmt = select(Meal)

    if filter_by == "deviations":
        stmt = stmt.where(Meal.eval_status.in_(["high_early", "late_rise", "low", "rollercoaster"]))
    elif filter_by == "with_activity":
        act_meal_ids = select(Activity.meal_id).where(Activity.meal_id.is_not(None))
        stmt = stmt.where(Meal.id.in_(act_meal_ids))

    if time_of_day in ("breakfast", "lunch", "dinner", "evening"):
        # PostgreSQL: EXTRACT(HOUR FROM eaten_at AT TIME ZONE 'Europe/Stockholm')
        local_hour = extract("hour", func.timezone(settings.timezone, Meal.eaten_at))
        if time_of_day == "breakfast":
            stmt = stmt.where(local_hour >= 5, local_hour < 10)
        elif time_of_day == "lunch":
            stmt = stmt.where(local_hour >= 10, local_hour < 15)
        elif time_of_day == "dinner":
            stmt = stmt.where(local_hour >= 15, local_hour < 21)
        elif time_of_day == "evening":
            stmt = stmt.where(or_(local_hour >= 21, local_hour < 5))

    if q and q.strip():
        term = q.strip().lower()
        stmt = stmt.where(
            or_(
                Meal.dish_name.ilike(f"%{term}%"),
                Meal.place_label.ilike(f"%{term}%"),
                Meal.user_note.ilike(f"%{term}%"),
                Meal.tags.any(term),
            )
        )

    use_geo = is_valid_coords(lat, lon)
    distances_by_id: dict[UUID, int] = {}
    if use_geo:
        min_lat, max_lat, min_lon, max_lon = bounding_box(float(lat), float(lon), radius_m)
        stmt = stmt.where(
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
        stmt = stmt.order_by(desc(Meal.eaten_at)).limit(min(max((limit + offset) * 4, 200), 1000))
        candidates = list((await db.execute(stmt)).scalars().all())
        filtered: list[Meal] = []
        for m in candidates:
            if m.lat is None or m.lon is None:
                continue
            dist = haversine_distance_m(float(lat), float(lon), float(m.lat), float(m.lon))
            if dist <= radius_m:
                distances_by_id[m.id] = int(round(dist))
                filtered.append(m)
        meals = filtered[offset : offset + limit]
    else:
        stmt = stmt.order_by(desc(Meal.eaten_at)).limit(limit).offset(offset)
        meals = list((await db.execute(stmt)).scalars().all())

    if not meals:
        return []

    curve_overrides = await enrich_meals_curves_with_corrections(db, meals)
    return [
        _to_meal_out(
            m,
            curve_data_override=curve_overrides.get(m.id),
            distance_m=distances_by_id.get(m.id),
        )
        for m in meals
    ]


@router.patch("/{meal_id}", response_model=MealOut)
async def update_meal(
    meal_id: UUID,
    body: MealUpdateRequest,
    _auth: AuthDep,
    db: AsyncSession = Depends(get_db),
) -> MealOut:
    meal = await db.get(Meal, meal_id)
    if not meal:
        raise HTTPException(status_code=404, detail="Måltiden hittades inte")

    if body.dish_name is not None:
        meal.dish_name = body.dish_name.strip()
    if "user_note" in body.model_fields_set:
        meal.user_note = body.user_note.strip() if body.user_note and body.user_note.strip() else None
    if body.eaten_at is not None:
        meal.eaten_at = body.eaten_at
    if "place_label" in body.model_fields_set:
        meal.place_label = body.place_label.strip()[:120] if body.place_label and body.place_label.strip() else None

    await db.commit()
    await db.refresh(meal)
    return _to_meal_out(meal)


@router.post("/{meal_id}/reevaluate", response_model=MealOut)
async def reevaluate_single_meal(
    meal_id: UUID,
    _auth: AuthDep,
    locale: LocaleDep,
    db: AsyncSession = Depends(get_db),
) -> MealOut:
    meal = await db.get(Meal, meal_id)
    if not meal:
        raise HTTPException(status_code=404, detail=tr(locale, "Måltiden hittades inte", "Meal not found"))

    if meal.eaten_at > datetime.now(timezone.utc) - timedelta(hours=5, minutes=15):
        raise HTTPException(
            status_code=400,
            detail=tr(
                locale,
                "Måltiden måste vara minst 5 timmar gammal för att utvärderas",
                "Meal must be at least 5 hours old to evaluate",
            ),
        )

    outcome = await reevaluate_meal(db, meal, locale=locale)
    if outcome not in ("evaluated", "incomplete_data"):
        raise HTTPException(
            status_code=503,
            detail=tr(
                locale,
                f"Kunde inte utvärdera om måltiden just nu ({outcome})",
                f"Could not re-evaluate meal right now ({outcome})",
            ),
        )

    await db.refresh(meal)
    return _to_meal_out(meal)


@router.delete("/{meal_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_meal(
    meal_id: UUID,
    _auth: AuthDep,
    db: AsyncSession = Depends(get_db),
) -> None:
    meal = await db.get(Meal, meal_id)
    if not meal:
        raise HTTPException(status_code=404, detail="Måltiden hittades inte")

    paths_to_delete = [meal.image_path, *(meal.extra_image_paths or [])]
    await db.delete(meal)
    await db.commit()
    for p in paths_to_delete:
        delete_image_file(p)
