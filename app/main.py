from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

import app.models  # noqa: F401 - registrerar tabeller på Base.metadata
from app.api import activities, auth, boluses, chat, corrections, health, jobs, meals
from app.auth import AuthDep
from app.config import get_settings
from app.database import AsyncSessionLocal, Base, engine
from app.services.image_service import get_image_full_path

logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    for warning_msg in settings.insecure_default_warnings():
        logger.warning("SECURITY WARNING: %s", warning_msg)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(
            text("ALTER TABLE meals ADD COLUMN IF NOT EXISTS extra_image_paths TEXT[] NOT NULL DEFAULT '{}'")
        )
        await conn.execute(
            text("ALTER TABLE meals ADD COLUMN IF NOT EXISTS ns_carbs_synced BOOLEAN NOT NULL DEFAULT FALSE")
        )
        await conn.execute(
            text("ALTER TABLE corrections ADD COLUMN IF NOT EXISTS sync_wanted BOOLEAN NOT NULL DEFAULT FALSE")
        )
        await conn.execute(
            text("ALTER TABLE meals ADD COLUMN IF NOT EXISTS components JSONB NOT NULL DEFAULT '[]'::jsonb")
        )
        await conn.execute(
            text("ALTER TABLE meals ADD COLUMN IF NOT EXISTS lat DOUBLE PRECISION")
        )
        await conn.execute(
            text("ALTER TABLE meals ADD COLUMN IF NOT EXISTS lon DOUBLE PRECISION")
        )
        await conn.execute(
            text("ALTER TABLE meals ADD COLUMN IF NOT EXISTS place_label TEXT")
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS idx_meals_location "
                "ON meals (lat, lon) WHERE lat IS NOT NULL AND lon IS NOT NULL"
            )
        )
        await conn.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_health_metrics_type_period_start "
                "ON health_metrics (metric_type, period_start)"
            )
        )
        # Engångsrensning av felaktigt ihopsummade sömnrader (> 20 h på ett dygn)
        await conn.execute(
            text("DELETE FROM health_metrics WHERE metric_type = 'sleep_hours' AND value > 20")
        )
    # Rensa och slå ihop eventuella befintliga överlappande dubbelpass från flera Health Connect-appar
    async with AsyncSessionLocal() as db:
        removed = await health.deduplicate_existing_activities(db)
        if removed:
            await db.commit()
    yield


app = FastAPI(title="Efterklok", version="1.0.0", lifespan=lifespan)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Permissions-Policy", "camera=(self), geolocation=(self), microphone=()")
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response

app.include_router(auth.router)
app.include_router(meals.router)
app.include_router(boluses.router)
app.include_router(activities.router)
app.include_router(corrections.router)
app.include_router(health.router)
app.include_router(health.ns_router)
app.include_router(jobs.router)
app.include_router(chat.router)


@app.get("/images/{year}/{month}/{filename}")
async def serve_meal_image(
    year: str,
    month: str,
    filename: str,
    _auth: AuthDep,
) -> FileResponse:
    rel_path = f"{year}/{month}/{filename}"
    try:
        full_path = get_image_full_path(rel_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Ogiltig bildsökväg") from exc

    if not full_path.is_file():
        raise HTTPException(status_code=404, detail="Bilden hittades inte")

    return FileResponse(
        path=full_path,
        media_type="image/webp",
        headers={"Cache-Control": "private, max-age=31536000"},
    )


@app.get("/api/ping")
async def ping() -> dict[str, str]:
    settings = get_settings()
    return {
        "status": "ok",
        "timezone": settings.timezone,
        "locale": settings.default_locale,
    }


if STATIC_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
