"""
Seed Efterklok with 100% synthetic demo data (meals, 5h CGM curves, GPS restaurant
clusters, activities, corrections, smartwatch metrics, and cached pattern insights).

Usage:
    python -m scripts.seed_demo          # Seed only if meals table is empty
    python -m scripts.seed_demo --reset  # Wipe existing rows and re-seed demo data
"""

import argparse
import asyncio
import math
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw
from sqlalchemy import delete, func, select

from app.config import get_settings
from app.database import AsyncSessionLocal, Base, engine
from app.models import Activity, Correction, HealthMetric, InsightsCache, Meal, PendingBolus


def _generate_demo_plate_webp(
    eaten_at: datetime,
    accent_rgb: tuple[int, int, int],
    secondary_rgb: tuple[int, int, int],
) -> str:
    """Creates a lightweight synthetic placeholder meal thumbnail (WebP) with Pillow."""
    settings = get_settings()
    img = Image.new("RGB", (480, 360), color=(15, 23, 42))
    draw = ImageDraw.Draw(img)

    # Outer & inner plate circles
    draw.ellipse((110, 50, 370, 310), fill=(30, 41, 59), outline=(71, 85, 105), width=4)
    draw.ellipse((136, 76, 344, 284), fill=(22, 30, 46), outline=(51, 65, 85), width=2)

    # Abstract food portions on plate
    draw.ellipse((158, 105, 265, 212), fill=accent_rgb)
    draw.ellipse((225, 148, 322, 245), fill=secondary_rgb)
    draw.ellipse((175, 195, 245, 258), fill=(34, 197, 94))

    # Stylized 16 cm insulin pen next to the plate
    draw.rounded_rectangle((392, 62, 412, 298), radius=6, fill=(220, 38, 38), outline=(15, 23, 42), width=2)
    draw.rectangle((392, 62, 412, 105), fill=(30, 41, 59))
    draw.rectangle((394, 266, 410, 298), fill=(34, 197, 94))

    subdir = f"{eaten_at:%Y}/{eaten_at:%m}"
    filename = f"demo-{uuid.uuid4().hex[:12]}.webp"
    rel_path = f"{subdir}/{filename}"
    full_path: Path = settings.image_storage_dir / subdir / filename
    full_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(full_path, format="WEBP", quality=82)
    return rel_path


def _build_cgm_curve(
    start_bg: float,
    peak_delta: float,
    peak_min: int,
    late_delta: float = 0.0,
    dip_delta: float = 0.0,
    dip_min: int = 180,
) -> list[dict[str, Any]]:
    """Generates smooth synthetic 5-minute CGM readings from t=-30 to t=300 min."""
    points: list[dict[str, Any]] = []
    for t in range(-30, 301, 5):
        if t <= 0:
            val = start_bg + 0.05 * math.sin(t / 15.0)
        else:
            # Primary meal wave
            sigma_p = max(35.0, peak_min * 0.55)
            primary = peak_delta * math.exp(-((t - peak_min) ** 2) / (2.0 * sigma_p**2))
            # Optional late fat/protein rise (FPU wave)
            late = late_delta * (1.0 / (1.0 + math.exp(-(t - 185.0) / 25.0))) if late_delta else 0.0
            # Optional hypo/exercise dip
            dip = dip_delta * math.exp(-((t - dip_min) ** 2) / (2.0 * 42.0**2)) if dip_delta else 0.0
            val = start_bg + primary + late - dip
        val = round(max(3.1, min(16.5, val)), 1)
        points.append({"t": t, "v": val})
    return points


async def seed_demo(*, reset: bool = False, locale: str | None = None) -> None:
    settings = get_settings()
    tz = settings.tz
    lang = (locale or settings.default_locale).strip().lower()
    is_sv = lang.startswith("sv")

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as db:
        existing_count = (await db.execute(select(func.count(Meal.id)))).scalar_one()
        if existing_count > 0 and not reset:
            print(f"Database already has {existing_count} meal(s). Pass --reset to replace with demo data.")
            return

        if reset:
            await db.execute(delete(Activity))
            await db.execute(delete(Correction))
            await db.execute(delete(PendingBolus))
            await db.execute(delete(HealthMetric))
            await db.execute(delete(InsightsCache))
            await db.execute(delete(Meal))
            await db.commit()

        now_local = datetime.now(tz).replace(minute=0, second=0, microsecond=0)

        def _at(days_ago: int, hour: int, minute: int = 0) -> datetime:
            dt_local = (now_local - timedelta(days=days_ago)).replace(hour=hour, minute=minute)
            return dt_local.astimezone(timezone.utc)

        # Synthetic restaurant coordinates (Stockholm central demo coordinates)
        pizzeria_lat, pizzeria_lon = 59.329300, 18.068600
        sushi_lat, sushi_lon = 59.332600, 18.064900

        meal_specs_sv = [
            {
                "eaten_at": _at(9, 18, 30),
                "dish_name": "Pizza Capricciosa",
                "carbs_g": 95, "fat_g": 32, "protein_g": 34,
                "absorption_speed": "slow_fat_protein",
                "components": [
                    {"name": "Pizzabotten", "carbs_g": 82, "fat_g": 6, "protein_g": 12},
                    {"name": "Ost & skinka", "carbs_g": 4, "fat_g": 24, "protein_g": 20},
                    {"name": "Tomatsås & svamp", "carbs_g": 9, "fat_g": 2, "protein_g": 2},
                ],
                "tags": ["pizza", "ost", "restaurang", "fett"],
                "lat": pizzeria_lat, "lon": pizzeria_lon, "place_label": "Pizzeria Demo",
                "insulin_u": 8.0, "prebolus": -10,
                "eval_status": "late_rise",
                "curve_pts": _build_cgm_curve(6.1, peak_delta=2.4, peak_min=75, late_delta=4.6),
                "ai_lesson": "8.0 E med 10m pre-bolus höll första 2h bra (8.5 mmol/L), men hög FPU gav sen stegring till 11.4 mmol/L vid +215 min.",
                "colors": ((234, 88, 12), (250, 204, 21)),
            },
            {
                "eaten_at": _at(7, 12, 15),
                "dish_name": "Lax- och avokadosushi (12 bitar)",
                "carbs_g": 82, "fat_g": 12, "protein_g": 26,
                "absorption_speed": "fast",
                "components": [
                    {"name": "Sushiris", "carbs_g": 78, "fat_g": 1, "protein_g": 6},
                    {"name": "Lax & avokado", "carbs_g": 4, "fat_g": 11, "protein_g": 20},
                ],
                "tags": ["sushi", "ris", "lax", "restaurang"],
                "lat": sushi_lat, "lon": sushi_lon, "place_label": "Sushi Corner Demo",
                "insulin_u": 7.5, "prebolus": -5,
                "eval_status": "high_early",
                "curve_pts": _build_cgm_curve(5.8, peak_delta=5.6, peak_min=65, late_delta=0.2),
                "ai_lesson": "Snabbt sushiris med bara 5m pre-bolus gav tidig topp på 11.4 mmol/L vid +65 min trots lagom totaldos.",
                "colors": ((248, 113, 113), (241, 245, 249)),
            },
            {
                "eaten_at": _at(6, 7, 45),
                "dish_name": "Havregrynsgröt med bär & mjölk",
                "carbs_g": 48, "fat_g": 7, "protein_g": 14,
                "absorption_speed": "medium",
                "components": [
                    {"name": "Havregrynsgröt", "carbs_g": 34, "fat_g": 4, "protein_g": 8},
                    {"name": "Mjölk", "carbs_g": 9, "fat_g": 3, "protein_g": 6},
                    {"name": "Blåbär", "carbs_g": 5, "fat_g": 0, "protein_g": 0},
                ],
                "tags": ["gröt", "havre", "frukost", "bär"],
                "lat": None, "lon": None, "place_label": None,
                "insulin_u": 5.5, "prebolus": -15,
                "eval_status": "in_range",
                "curve_pts": _build_cgm_curve(5.6, peak_delta=2.7, peak_min=55),
                "ai_lesson": "5.5 E med 15m pre-bolus på morgonen gav jämn kurva med topp 8.3 mmol/L (+55 min) och 100% TIR.",
                "colors": ((217, 119, 6), (99, 102, 241)),
            },
            {
                "eaten_at": _at(5, 19, 0),
                "dish_name": "Kebabtallrik med pommes",
                "carbs_g": 74, "fat_g": 34, "protein_g": 36,
                "absorption_speed": "slow_fat_protein",
                "components": [
                    {"name": "Pommes frites", "carbs_g": 62, "fat_g": 16, "protein_g": 6},
                    {"name": "Kebabkött", "carbs_g": 4, "fat_g": 12, "protein_g": 28},
                    {"name": "Vitlökssås & sallad", "carbs_g": 8, "fat_g": 6, "protein_g": 2},
                ],
                "tags": ["kebab", "pommes", "restaurang", "fett"],
                "lat": pizzeria_lat + 0.00018, "lon": pizzeria_lon - 0.00015, "place_label": "Pizzeria Demo",
                "insulin_u": 7.0, "prebolus": -10,
                "eval_status": "in_range",
                "curve_pts": _build_cgm_curve(6.0, peak_delta=2.2, peak_min=80, late_delta=1.4),
                "ai_lesson": "7.0 E vid start + 2.0 E uppföljning efter 2h (totalt 9.0 E) höll Pizzeria Demo stadigt inom 5.9–8.4 mmol/L.",
                "extra_bolus": (120, 2.0),
                "colors": ((180, 83, 9), (250, 204, 21)),
            },
            {
                "eaten_at": _at(4, 12, 30),
                "dish_name": "Kycklingwok med jasminris",
                "carbs_g": 68, "fat_g": 14, "protein_g": 35,
                "absorption_speed": "medium",
                "components": [
                    {"name": "Jasminris", "carbs_g": 56, "fat_g": 1, "protein_g": 5},
                    {"name": "Kyckling & woksås", "carbs_g": 12, "fat_g": 13, "protein_g": 30},
                ],
                "tags": ["kyckling", "wok", "ris", "lunch"],
                "lat": None, "lon": None, "place_label": None,
                "insulin_u": 6.0, "prebolus": -10,
                "eval_status": "low",
                "curve_pts": _build_cgm_curve(5.4, peak_delta=2.1, peak_min=45, dip_delta=1.9, dip_min=150),
                "ai_lesson": "6.0 E före gympass gav dipp ner till 3.5 mmol/L (+150 min) och krävde 15 g snabba KH.",
                "has_activity": ("gym", 90, 60, "high", 136),
                "correction": (150, "carbs", 15, "g", "Dextro efter gym"),
                "colors": ((245, 158, 11), (241, 245, 249)),
            },
            {
                "eaten_at": _at(3, 18, 15),
                "dish_name": "Pasta Carbonara",
                "carbs_g": 84, "fat_g": 30, "protein_g": 32,
                "absorption_speed": "slow_fat_protein",
                "components": [
                    {"name": "Spaghetti", "carbs_g": 78, "fat_g": 2, "protein_g": 12},
                    {"name": "Gräddsås, ost & bacon", "carbs_g": 6, "fat_g": 28, "protein_g": 20},
                ],
                "tags": ["pasta", "gräddsås", "restaurang", "fett"],
                "lat": pizzeria_lat - 0.00012, "lon": pizzeria_lon + 0.00010, "place_label": "Pizzeria Demo",
                "insulin_u": 8.5, "prebolus": -10,
                "eval_status": "rollercoaster",
                "curve_pts": _build_cgm_curve(5.7, peak_delta=1.4, peak_min=40, dip_delta=2.0, dip_min=85, late_delta=5.8),
                "ai_lesson": "För stor initial bolus (8.5 E) gav tidig dipp (3.7 mmol/L +85 min) och sen FPU-rekyl (11.5 mmol/L +240 min).",
                "correction": (85, "carbs", 15, "g", "Godis"),
                "colors": ((250, 204, 21), (239, 68, 68)),
            },
            {
                "eaten_at": _at(2, 12, 0),
                "dish_name": "Lax- och avokadosushi (12 bitar)",
                "carbs_g": 82, "fat_g": 12, "protein_g": 26,
                "absorption_speed": "fast",
                "components": [
                    {"name": "Sushiris", "carbs_g": 78, "fat_g": 1, "protein_g": 6},
                    {"name": "Lax & avokado", "carbs_g": 4, "fat_g": 11, "protein_g": 20},
                ],
                "tags": ["sushi", "ris", "lax", "restaurang"],
                "lat": sushi_lat + 0.00009, "lon": sushi_lon - 0.00008, "place_label": "Sushi Corner Demo",
                "insulin_u": 7.5, "prebolus": -15,
                "eval_status": "in_range",
                "curve_pts": _build_cgm_curve(5.9, peak_delta=2.8, peak_min=60),
                "ai_lesson": "Samma 7.5 E men med 15m pre-bolus på Sushi Corner Demo kapade toppen till 8.7 mmol/L (100% TIR).",
                "colors": ((248, 113, 113), (241, 245, 249)),
            },
            {
                "eaten_at": _at(1, 18, 0),
                "dish_name": "Ugnsbakad lax med kokt potatis & kall sås",
                "carbs_g": 46, "fat_g": 22, "protein_g": 34,
                "absorption_speed": "medium",
                "components": [
                    {"name": "Kokt potatis", "carbs_g": 40, "fat_g": 0, "protein_g": 4},
                    {"name": "Laxfilé", "carbs_g": 0, "fat_g": 16, "protein_g": 28},
                    {"name": "Crème fraîche-sås", "carbs_g": 6, "fat_g": 6, "protein_g": 2},
                ],
                "tags": ["lax", "potatis", "fisk", "middag"],
                "lat": None, "lon": None, "place_label": None,
                "insulin_u": 4.5, "prebolus": -10,
                "eval_status": "in_range",
                "curve_pts": _build_cgm_curve(6.2, peak_delta=2.0, peak_min=70, late_delta=0.6),
                "ai_lesson": "4.5 E med 10m pre-bolus och kvällspromenad höll kurvan helt platt (6.2–8.2 mmol/L).",
                "has_activity": ("walk", 65, 35, "low", 104),
                "colors": ((251, 146, 60), (254, 240, 138)),
            },
            {
                "eaten_at": _at(1, 8, 0),
                "dish_name": "Surdegsmackor med ost & ägg",
                "carbs_g": 44, "fat_g": 16, "protein_g": 22,
                "absorption_speed": "medium",
                "components": [
                    {"name": "Surdegsbröd (2 skivor)", "carbs_g": 42, "fat_g": 2, "protein_g": 8},
                    {"name": "Ost & kokt ägg", "carbs_g": 2, "fat_g": 14, "protein_g": 14},
                ],
                "tags": ["macka", "bröd", "frukost", "ägg"],
                "lat": None, "lon": None, "place_label": None,
                "insulin_u": 5.0, "prebolus": -5,
                "eval_status": "high_early",
                "curve_pts": _build_cgm_curve(6.4, peak_delta=4.3, peak_min=65),
                "ai_lesson": "5m pre-bolus var för kort till morgonbröd — steg till 10.7 mmol/L vid +65 min.",
                "correction": (70, "exercise", 50, "reps", "Armhävningar"),
                "colors": ((217, 119, 6), (250, 204, 21)),
            },
        ]

        meal_specs_en = [
            {
                "eaten_at": _at(9, 18, 30),
                "dish_name": "Pizza Capricciosa",
                "carbs_g": 95, "fat_g": 32, "protein_g": 34,
                "absorption_speed": "slow_fat_protein",
                "components": [
                    {"name": "Pizza dough", "carbs_g": 82, "fat_g": 6, "protein_g": 12},
                    {"name": "Cheese & ham", "carbs_g": 4, "fat_g": 24, "protein_g": 20},
                    {"name": "Tomato sauce & mushrooms", "carbs_g": 9, "fat_g": 2, "protein_g": 2},
                ],
                "tags": ["pizza", "cheese", "restaurant", "high-fat"],
                "lat": pizzeria_lat, "lon": pizzeria_lon, "place_label": "Pizzeria Demo",
                "insulin_u": 8.0, "prebolus": -10,
                "eval_status": "late_rise",
                "curve_pts": _build_cgm_curve(6.1, peak_delta=2.4, peak_min=75, late_delta=4.6),
                "ai_lesson": "8.0 U with 10m pre-bolus held the first 2h steady (8.5 mmol/L), but high FPU caused a late rise to 11.4 mmol/L at +215 min.",
                "colors": ((234, 88, 12), (250, 204, 21)),
            },
            {
                "eaten_at": _at(7, 12, 15),
                "dish_name": "Salmon & Avocado Sushi (12 pcs)",
                "carbs_g": 82, "fat_g": 12, "protein_g": 26,
                "absorption_speed": "fast",
                "components": [
                    {"name": "Sushi rice", "carbs_g": 78, "fat_g": 1, "protein_g": 6},
                    {"name": "Salmon & avocado", "carbs_g": 4, "fat_g": 11, "protein_g": 20},
                ],
                "tags": ["sushi", "rice", "salmon", "restaurant"],
                "lat": sushi_lat, "lon": sushi_lon, "place_label": "Sushi Corner Demo",
                "insulin_u": 7.5, "prebolus": -5,
                "eval_status": "high_early",
                "curve_pts": _build_cgm_curve(5.8, peak_delta=5.6, peak_min=65, late_delta=0.2),
                "ai_lesson": "Fast sushi rice with only 5m pre-bolus spiked early to 11.4 mmol/L at +65 min despite a reasonable total dose.",
                "colors": ((248, 113, 113), (241, 245, 249)),
            },
            {
                "eaten_at": _at(6, 7, 45),
                "dish_name": "Oatmeal with Berries & Milk",
                "carbs_g": 48, "fat_g": 7, "protein_g": 14,
                "absorption_speed": "medium",
                "components": [
                    {"name": "Oatmeal", "carbs_g": 34, "fat_g": 4, "protein_g": 8},
                    {"name": "Milk", "carbs_g": 9, "fat_g": 3, "protein_g": 6},
                    {"name": "Blueberries", "carbs_g": 5, "fat_g": 0, "protein_g": 0},
                ],
                "tags": ["oatmeal", "oats", "breakfast", "berries"],
                "lat": None, "lon": None, "place_label": None,
                "insulin_u": 5.5, "prebolus": -15,
                "eval_status": "in_range",
                "curve_pts": _build_cgm_curve(5.6, peak_delta=2.7, peak_min=55),
                "ai_lesson": "5.5 U with 15m morning pre-bolus produced a smooth curve peaking at 8.3 mmol/L (+55 min) with 100% TIR.",
                "colors": ((217, 119, 6), (99, 102, 241)),
            },
            {
                "eaten_at": _at(5, 19, 0),
                "dish_name": "Kebab Plate with Fries",
                "carbs_g": 74, "fat_g": 34, "protein_g": 36,
                "absorption_speed": "slow_fat_protein",
                "components": [
                    {"name": "French fries", "carbs_g": 62, "fat_g": 16, "protein_g": 6},
                    {"name": "Kebab meat", "carbs_g": 4, "fat_g": 12, "protein_g": 28},
                    {"name": "Garlic sauce & salad", "carbs_g": 8, "fat_g": 6, "protein_g": 2},
                ],
                "tags": ["kebab", "fries", "restaurant", "high-fat"],
                "lat": pizzeria_lat + 0.00018, "lon": pizzeria_lon - 0.00015, "place_label": "Pizzeria Demo",
                "insulin_u": 7.0, "prebolus": -10,
                "eval_status": "in_range",
                "curve_pts": _build_cgm_curve(6.0, peak_delta=2.2, peak_min=80, late_delta=1.4),
                "ai_lesson": "7.0 U up front + 2.0 U follow-up at +2h (9.0 U total) kept Pizzeria Demo steady at 5.9–8.4 mmol/L.",
                "extra_bolus": (120, 2.0),
                "colors": ((180, 83, 9), (250, 204, 21)),
            },
            {
                "eaten_at": _at(4, 12, 30),
                "dish_name": "Chicken Stir-Fry with Jasmine Rice",
                "carbs_g": 68, "fat_g": 14, "protein_g": 35,
                "absorption_speed": "medium",
                "components": [
                    {"name": "Jasmine rice", "carbs_g": 56, "fat_g": 1, "protein_g": 5},
                    {"name": "Chicken & stir-fry sauce", "carbs_g": 12, "fat_g": 13, "protein_g": 30},
                ],
                "tags": ["chicken", "stir-fry", "rice", "lunch"],
                "lat": None, "lon": None, "place_label": None,
                "insulin_u": 6.0, "prebolus": -10,
                "eval_status": "low",
                "curve_pts": _build_cgm_curve(5.4, peak_delta=2.1, peak_min=45, dip_delta=1.9, dip_min=150),
                "ai_lesson": "6.0 U before a gym session dropped to 3.5 mmol/L (+150 min) and required 15 g rescue carbs.",
                "has_activity": ("gym", 90, 60, "high", 136),
                "correction": (150, "carbs", 15, "g", "Dextrose post-gym"),
                "colors": ((245, 158, 11), (241, 245, 249)),
            },
            {
                "eaten_at": _at(3, 18, 15),
                "dish_name": "Pasta Carbonara",
                "carbs_g": 84, "fat_g": 30, "protein_g": 32,
                "absorption_speed": "slow_fat_protein",
                "components": [
                    {"name": "Spaghetti", "carbs_g": 78, "fat_g": 2, "protein_g": 12},
                    {"name": "Cream, cheese & bacon", "carbs_g": 6, "fat_g": 28, "protein_g": 20},
                ],
                "tags": ["pasta", "cream-sauce", "restaurant", "high-fat"],
                "lat": pizzeria_lat - 0.00012, "lon": pizzeria_lon + 0.00010, "place_label": "Pizzeria Demo",
                "insulin_u": 8.5, "prebolus": -10,
                "eval_status": "rollercoaster",
                "curve_pts": _build_cgm_curve(5.7, peak_delta=1.4, peak_min=40, dip_delta=2.0, dip_min=85, late_delta=5.8),
                "ai_lesson": "Large upfront bolus (8.5 U) caused an early dip (3.7 mmol/L +85 min) followed by a late FPU rebound (11.5 mmol/L +240 min).",
                "correction": (85, "carbs", 15, "g", "Candy"),
                "colors": ((250, 204, 21), (239, 68, 68)),
            },
            {
                "eaten_at": _at(2, 12, 0),
                "dish_name": "Salmon & Avocado Sushi (12 pcs)",
                "carbs_g": 82, "fat_g": 12, "protein_g": 26,
                "absorption_speed": "fast",
                "components": [
                    {"name": "Sushi rice", "carbs_g": 78, "fat_g": 1, "protein_g": 6},
                    {"name": "Salmon & avocado", "carbs_g": 4, "fat_g": 11, "protein_g": 20},
                ],
                "tags": ["sushi", "rice", "salmon", "restaurant"],
                "lat": sushi_lat + 0.00009, "lon": sushi_lon - 0.00008, "place_label": "Sushi Corner Demo",
                "insulin_u": 7.5, "prebolus": -15,
                "eval_status": "in_range",
                "curve_pts": _build_cgm_curve(5.9, peak_delta=2.8, peak_min=60),
                "ai_lesson": "Same 7.5 U with a 15m pre-bolus at Sushi Corner Demo capped the peak at 8.7 mmol/L (100% TIR).",
                "colors": ((248, 113, 113), (241, 245, 249)),
            },
            {
                "eaten_at": _at(1, 18, 0),
                "dish_name": "Baked Salmon with Boiled Potatoes & Sauce",
                "carbs_g": 46, "fat_g": 22, "protein_g": 34,
                "absorption_speed": "medium",
                "components": [
                    {"name": "Boiled potatoes", "carbs_g": 40, "fat_g": 0, "protein_g": 4},
                    {"name": "Salmon fillet", "carbs_g": 0, "fat_g": 16, "protein_g": 28},
                    {"name": "Crème fraîche sauce", "carbs_g": 6, "fat_g": 6, "protein_g": 2},
                ],
                "tags": ["salmon", "potatoes", "fish", "dinner"],
                "lat": None, "lon": None, "place_label": None,
                "insulin_u": 4.5, "prebolus": -10,
                "eval_status": "in_range",
                "curve_pts": _build_cgm_curve(6.2, peak_delta=2.0, peak_min=70, late_delta=0.6),
                "ai_lesson": "4.5 U with 10m pre-bolus and an evening walk kept the curve flat (6.2–8.2 mmol/L).",
                "has_activity": ("walk", 65, 35, "low", 104),
                "colors": ((251, 146, 60), (254, 240, 138)),
            },
            {
                "eaten_at": _at(1, 8, 0),
                "dish_name": "Sourdough Toast with Cheese & Egg",
                "carbs_g": 44, "fat_g": 16, "protein_g": 22,
                "absorption_speed": "medium",
                "components": [
                    {"name": "Sourdough bread (2 slices)", "carbs_g": 42, "fat_g": 2, "protein_g": 8},
                    {"name": "Cheese & boiled egg", "carbs_g": 2, "fat_g": 14, "protein_g": 14},
                ],
                "tags": ["toast", "bread", "breakfast", "egg"],
                "lat": None, "lon": None, "place_label": None,
                "insulin_u": 5.0, "prebolus": -5,
                "eval_status": "high_early",
                "curve_pts": _build_cgm_curve(6.4, peak_delta=4.3, peak_min=65),
                "ai_lesson": "5m pre-bolus was too short for morning bread — peaked at 10.7 mmol/L at +65 min.",
                "correction": (70, "exercise", 50, "reps", "Push-ups"),
                "colors": ((217, 119, 6), (250, 204, 21)),
            },
        ]

        meal_specs = meal_specs_sv if is_sv else meal_specs_en

        created_meals: list[Meal] = []
        for spec in meal_specs:
            eaten_at = spec["eaten_at"]
            img_path = _generate_demo_plate_webp(eaten_at, spec["colors"][0], spec["colors"][1])
            pts = spec["curve_pts"]
            post_pts = [p for p in pts if 0 <= p["t"] <= 300]
            bg_start = next((p["v"] for p in pts if p["t"] == 0), post_pts[0]["v"])
            peak_pt = max(post_pts, key=lambda p: p["v"])
            nadir_pt = min(post_pts, key=lambda p: p["v"])
            end_pt = post_pts[-1]
            in_range = sum(1 for p in post_pts if settings.target_bg_low <= p["v"] <= settings.target_bg_high)
            tir_pct = int(round(100 * in_range / len(post_pts)))

            insulin_curve = [{"t": spec["prebolus"], "u": spec["insulin_u"], "kind": "bolus", "ns_id": "demo"}]
            total_ins = spec["insulin_u"]
            if "extra_bolus" in spec:
                et, eu = spec["extra_bolus"]
                insulin_curve.append({"t": et, "u": eu, "kind": "bolus", "ns_id": "demo-2"})
                total_ins += eu

            window_acts: list[dict[str, Any]] = []
            if "has_activity" in spec:
                atype, offset_m, dur_m, _inten, avg_hr = spec["has_activity"]
                label_map = (
                    {"gym": "Gym", "walk": "Promenad", "cycling": "Cykling", "running": "Löpning"}
                    if is_sv
                    else {"gym": "Gym", "walk": "Walk", "cycling": "Cycling", "running": "Running"}
                )
                window_acts.append({
                    "t_start": offset_m,
                    "t_end": offset_m + dur_m,
                    "type": atype,
                    "label": f"{label_map.get(atype, atype)} ({dur_m}m)",
                    "avg_hr": avg_hr,
                })

            curve_data = {
                "target_low": settings.target_bg_low,
                "target_high": settings.target_bg_high,
                "cgm": pts,
                "insulin": insulin_curve,
                "activities": window_acts,
                "overlapping_meals": [],
                "corrections": [],
                "steps_5h": 2400 if "has_activity" not in spec else 5800,
            }

            meal = Meal(
                eaten_at=eaten_at,
                image_path=img_path,
                extra_image_paths=[],
                user_note=("Demo-måltid" if is_sv else "Demo meal") if spec["place_label"] else None,
                lat=spec["lat"],
                lon=spec["lon"],
                place_label=spec["place_label"],
                dish_name=spec["dish_name"],
                carbs_g=spec["carbs_g"],
                fat_g=spec["fat_g"],
                protein_g=spec["protein_g"],
                absorption_speed=spec["absorption_speed"],
                components=spec["components"],
                tags=spec["tags"],
                initial_advice=spec["ai_lesson"],
                matched_meal_ids=[],
                logged_insulin_u=Decimal(str(spec["insulin_u"])),
                logged_insulin_at=eaten_at + timedelta(minutes=spec["prebolus"]),
                ns_treatment_id="demo-synced",
                ns_carbs_synced=True,
                eval_status=spec["eval_status"],
                bg_start=Decimal(str(bg_start)),
                bg_peak=Decimal(str(peak_pt["v"])),
                bg_peak_min=peak_pt["t"],
                bg_nadir=Decimal(str(nadir_pt["v"])),
                bg_nadir_min=nadir_pt["t"],
                bg_end=Decimal(str(end_pt["v"])),
                tir_5h_pct=tir_pct,
                insulin_total_u=Decimal(str(total_ins)),
                curve_data=curve_data,
                ai_lesson=spec["ai_lesson"],
                evaluated_at=eaten_at + timedelta(hours=6),
            )
            db.add(meal)
            await db.flush()
            created_meals.append(meal)

            if "has_activity" in spec:
                atype, offset_m, dur_m, inten, avg_hr = spec["has_activity"]
                db.add(
                    Activity(
                        activity_type=atype,
                        started_at=eaten_at + timedelta(minutes=offset_m),
                        duration_min=dur_m,
                        intensity=inten,
                        note="Demo-pass" if is_sv else "Demo workout",
                        avg_hr=avg_hr,
                        max_hr=avg_hr + 24,
                        source="sync",
                        external_id=f"demo-act-{meal.id}",
                        meal_id=meal.id,
                    )
                )

            if "correction" in spec:
                ct, ckind, camt, cunit, cnote = spec["correction"]
                db.add(
                    Correction(
                        occurred_at=eaten_at + timedelta(minutes=ct),
                        kind=ckind,
                        amount=float(camt),
                        unit=cunit,
                        note=cnote,
                        sync_wanted=False,
                        nightscout_synced=False,
                    )
                )

        # Extra standalone workout
        db.add(
            Activity(
                activity_type="running",
                started_at=_at(2, 17, 30),
                duration_min=40,
                intensity="high",
                note="Intervaller 6 km (demo)" if is_sv else "Intervals 6 km (demo)",
                distance_km=Decimal("6.10"),
                avg_hr=154,
                max_hr=178,
                source="sync",
                external_id="demo-run-standalone",
            )
        )

        # 7 days of synthetic smartwatch metrics
        today_local = datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0)
        for day_offset in range(7):
            day_dt = (today_local - timedelta(days=day_offset)).astimezone(timezone.utc)
            db.add(HealthMetric(
                metric_type="steps_daily",
                period_start=day_dt,
                period_end=day_dt + timedelta(hours=24),
                value=Decimal(str(7800 + (day_offset % 3) * 1950)),
                source="demo",
            ))
            db.add(HealthMetric(
                metric_type="resting_hr",
                period_start=day_dt + timedelta(hours=6),
                period_end=day_dt + timedelta(hours=6),
                value=Decimal(str(56 + (day_offset % 4))),
                source="demo",
            ))
            db.add(HealthMetric(
                metric_type="sleep_hours",
                period_start=day_dt + timedelta(hours=7),
                period_end=day_dt + timedelta(hours=7),
                value=Decimal(str(round(6.6 + (day_offset % 3) * 0.6, 1))),
                source="demo",
            ))

        # Recent hourly steps + HR for today's card
        now_utc = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        db.add(HealthMetric(
            metric_type="steps_hourly",
            period_start=now_utc - timedelta(hours=1),
            period_end=now_utc,
            value=Decimal("1420"),
            source="demo",
        ))
        db.add(HealthMetric(
            metric_type="hr_avg",
            period_start=now_utc - timedelta(minutes=15),
            period_end=now_utc,
            value=Decimal("64"),
            source="demo",
        ))

        # Cached pattern insights
        insights_payload = (
            {
                "summary": (
                    "Under den syntetiska demoperioden låg måltiderna stabilast vid 15 min pre-bolus till snabba "
                    "kolhydrater och vid delad dos för restaurangmat med hög FPU (Pizzeria Demo)."
                ),
                "patterns": [
                    {
                        "title": "Pre-bolus avgör snabba kolhydrater",
                        "category": "timing",
                        "observation": "På Sushi Corner Demo gav 5m pre-bolus en topp på 11.4 mmol/L, medan 15m pre-bolus höll samma rätt under 8.7 mmol/L.",
                        "recommendation": "Prioritera 12–15 min pre-bolus för vitt ris och morgonbröd när startvärdet tillåter.",
                    },
                    {
                        "title": "Hög FPU ger sena stegringar efter 2–4h",
                        "category": "fpu",
                        "observation": "Pizza och Pasta Carbonara (FPU >= 3.8) på Pizzeria Demo steg efter +180 min när hela dosen togs vid start.",
                        "recommendation": "Jämför tidigare kurvor från Pizzeria Demo och överväg uppdelad dosering vid FPU >= 2.0.",
                    },
                    {
                        "title": "Träning inom 2h ökar känsligheten tydligt",
                        "category": "activity",
                        "observation": "Kycklingwok före gympass dippade till 3.5 mmol/L (+150 min), medan kvällspromenad efter lax gav helt plan kurva.",
                        "recommendation": "Logga planerad träning redan i måltidskortet så tidigare träningsmåltider lyfts fram.",
                    },
                ],
                "time_of_day_stats": [
                    {"bucket": "breakfast", "label": "🌅 Frukost (05–10)", "total": 2, "in_range": 1, "avg_tir_pct": 85},
                    {"bucket": "lunch", "label": "☀️ Lunch (10–15)", "total": 3, "in_range": 1, "avg_tir_pct": 81},
                    {"bucket": "dinner", "label": "🍽️ Middag (15–21)", "total": 4, "in_range": 2, "avg_tir_pct": 86},
                ],
            }
            if is_sv
            else {
                "summary": (
                    "Across the synthetic demo period, curves stayed flattest with a 15 min pre-bolus on fast carbs "
                    "and split dosing on high-FPU restaurant meals (Pizzeria Demo)."
                ),
                "patterns": [
                    {
                        "title": "Pre-bolus timing drives fast-carb peaks",
                        "category": "timing",
                        "observation": "At Sushi Corner Demo, a 5m pre-bolus peaked at 11.4 mmol/L, whereas a 15m pre-bolus kept the same dish under 8.7 mmol/L.",
                        "recommendation": "Aim for a 12–15 min pre-bolus on white rice and breakfast bread when starting glucose allows.",
                    },
                    {
                        "title": "High FPU triggers late 2–4h rises",
                        "category": "fpu",
                        "observation": "Pizza and Pasta Carbonara (FPU >= 3.8) at Pizzeria Demo rose after +180 min when bolused all upfront.",
                        "recommendation": "Review previous Pizzeria Demo curves and watch for delayed absorption whenever FPU >= 2.0.",
                    },
                    {
                        "title": "Workouts within 2h markedly boost sensitivity",
                        "category": "activity",
                        "observation": "Chicken stir-fry before a gym session dipped to 3.5 mmol/L (+150 min), while a post-dinner walk after salmon stayed flat.",
                        "recommendation": "Tag planned workouts right in the New Meal form so prior exercise meals surface automatically.",
                    },
                ],
                "time_of_day_stats": [
                    {"bucket": "breakfast", "label": "🌅 Breakfast (05–10)", "total": 2, "in_range": 1, "avg_tir_pct": 85},
                    {"bucket": "lunch", "label": "☀️ Lunch (10–15)", "total": 3, "in_range": 1, "avg_tir_pct": 81},
                    {"bucket": "dinner", "label": "🍽️ Dinner (15–21)", "total": 4, "in_range": 2, "avg_tir_pct": 86},
                ],
            }
        )
        db.add(
            InsightsCache(
                meals_analyzed=len(created_meals),
                avg_tir_pct=84,
                payload=insights_payload,
            )
        )

        await db.commit()
        print(f"Seeded {len(created_meals)} synthetic demo meals ({'sv' if is_sv else 'en'}), activities, corrections, watch metrics, and insights!")


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed Efterklok with synthetic demo data")
    parser.add_argument("--reset", action="store_true", help="Clear existing database rows before seeding")
    parser.add_argument("--lang", choices=["en", "sv"], default=None, help="Seed language (defaults to APP_LOCALE)")
    args = parser.parse_args()
    asyncio.run(seed_demo(reset=args.reset, locale=args.lang))


if __name__ == "__main__":
    main()
