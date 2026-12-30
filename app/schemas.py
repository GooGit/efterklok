from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Gemini Structured Outputs
# ---------------------------------------------------------------------------
class MealComponent(BaseModel):
    name: str = Field(description="Short component name in the system prompt's target language (e.g., 'Pasta', 'Cream sauce').")
    carbs_g: int = Field(ge=0, description="Estimated grams of carbohydrates in this component.")
    fat_g: int = Field(default=0, ge=0, description="Estimated grams of fat in this component.")
    protein_g: int = Field(default=0, ge=0, description="Estimated grams of protein in this component.")


class MealVisionResponse(BaseModel):
    dish_name: str = Field(
        description="Short, natural dish name in the system prompt's target language."
    )
    carbs_g: int = Field(description="Estimated grams of carbohydrates.")
    fat_g: int = Field(description="Estimated grams of fat.")
    protein_g: int = Field(description="Estimated grams of protein.")
    absorption_speed: Literal["fast", "medium", "slow_fat_protein"] = Field(
        description=(
            "Estimated absorption profile: 'slow_fat_protein' for pizza/cream sauces/high fat, "
            "'fast' for rapid carbs, otherwise 'medium'."
        )
    )
    components: list[MealComponent] = Field(
        default_factory=list,
        description="1–5 clear plate components (e.g., pasta, sauce, bread, drink) summing to the total.",
    )
    tags: list[str] = Field(
        description=(
            "5–8 searchable lowercase singular tags in the system prompt's target language."
        )
    )
    matched_meal_ids: list[str] = Field(
        default_factory=list,
        description="Up to 3 most relevant meal IDs from the provided past meal history.",
    )
    initial_advice: str = Field(
        description=(
            "Concise summary (2–4 sentences in the system prompt's target language) based on history, macros/FPU, "
            "CGM/IOB/COB, and activity (following the system prompt's dose-estimate setting), plus optional 1 short follow-up question."
        )
    )


class NightlyEvalResponse(BaseModel):
    eval_status: Literal["in_range", "high_early", "late_rise", "low", "rollercoaster"] = Field(
        description=(
            "in_range: Stayed within target range per system prompt rules without extra insulin/exercise. "
            "high_early: Rose above upper target within 0–120 min OR required downward correction within 0–120 min. "
            "late_rise: Rose above upper target after >120 min OR required downward correction after >120 min. "
            "low: Dropped below lower target OR required carb rescue beyond system prompt threshold. "
            "rollercoaster: Both significant high and low occurred during the 5h window."
        )
    )
    ai_lesson: str = Field(
        description=(
            "1–2 concise, concrete sentences in the system prompt's target language citing actual numbers "
            "(units taken, peak/nadir in mmol/L and timing) and a takeaway for next time."
        )
    )


# ---------------------------------------------------------------------------
# API Schemas: Auth
# ---------------------------------------------------------------------------
class LoginRequest(BaseModel):
    pin: str


# ---------------------------------------------------------------------------
# API Schemas: Meals
# ---------------------------------------------------------------------------
class MacrosOut(BaseModel):
    carbs_g: int
    fat_g: int
    protein_g: int
    absorption_speed: str
    fpu: float = 0.0


class PastMealRefOut(BaseModel):
    id: UUID
    eaten_at: datetime
    dish_name: str
    eval_status: str
    insulin_total_u: float | None = None
    bg_peak: float | None = None
    bg_peak_min: int | None = None
    bg_nadir: float | None = None
    bg_nadir_min: int | None = None
    ai_lesson: str | None = None
    curve_data: dict[str, Any] | None = None
    place_label: str | None = None
    distance_m: int | None = None


class MealOut(BaseModel):
    id: UUID
    eaten_at: datetime
    image_url: str
    extra_image_urls: list[str] = Field(default_factory=list)
    user_note: str | None = None
    lat: float | None = None
    lon: float | None = None
    place_label: str | None = None
    distance_m: int | None = None
    dish_name: str
    macros: MacrosOut
    components: list[MealComponent] = Field(default_factory=list)
    tags: list[str]
    initial_advice: str | None = None
    similar_past_meals: list[PastMealRefOut] = Field(default_factory=list)

    logged_insulin_u: float | None = None
    logged_insulin_at: datetime | None = None
    ns_treatment_id: str | None = None

    eval_status: str
    bg_start: float | None = None
    bg_peak: float | None = None
    bg_peak_min: int | None = None
    bg_nadir: float | None = None
    bg_nadir_min: int | None = None
    bg_end: float | None = None
    tir_5h_pct: int | None = None
    insulin_total_u: float | None = None

    curve_data: dict[str, Any] | None = None
    ai_lesson: str | None = None
    evaluated_at: datetime | None = None


class MealUpdateRequest(BaseModel):
    dish_name: str | None = None
    user_note: str | None = None
    eaten_at: datetime | None = None
    place_label: str | None = Field(default=None, max_length=120)


class LogInsulinRequest(BaseModel):
    insulin_u: float = Field(gt=0, le=50)
    given_at: datetime | None = None


class LogInsulinResponse(BaseModel):
    meal_id: UUID
    logged_insulin_u: float
    logged_insulin_at: datetime
    ns_treatment_id: str | None = None
    synced_to_nightscout: bool
    message: str


# ---------------------------------------------------------------------------
# API Schemas: Activities & Health Sync
# ---------------------------------------------------------------------------
ActivityType = Literal["gym", "walk", "cycling", "running", "other"]
IntensityType = Literal["low", "moderate", "high"]


class ActivityCreate(BaseModel):
    activity_type: ActivityType
    started_at: datetime
    duration_min: int = Field(default=60, ge=5, le=600)
    intensity: IntensityType = "moderate"
    note: str | None = None
    distance_km: float | None = None
    avg_hr: int | None = None
    max_hr: int | None = None
    calories_kcal: int | None = None
    steps: int | None = None


class ActivityOut(BaseModel):
    id: UUID
    activity_type: str
    started_at: datetime
    duration_min: int
    intensity: str
    note: str | None = None
    distance_km: float | None = None
    avg_hr: int | None = None
    max_hr: int | None = None
    calories_kcal: int | None = None
    steps: int | None = None
    source: str
    meal_id: UUID | None = None


class WorkoutSyncItem(BaseModel):
    external_id: str
    activity_type: ActivityType
    started_at: datetime
    duration_min: int = Field(ge=1, le=1440)
    intensity: IntensityType = "moderate"
    note: str | None = None
    distance_km: float | None = None
    avg_hr: int | None = None
    max_hr: int | None = None
    calories_kcal: int | None = None
    steps: int | None = None


class HealthMetricSyncItem(BaseModel):
    metric_type: Literal["steps_hourly", "steps_daily", "resting_hr", "hr_avg", "sleep_hours"]
    period_start: datetime
    period_end: datetime
    value: float
    source: str = "sync"


class HealthSyncRequest(BaseModel):
    source: str = "health_connect"
    workouts: list[WorkoutSyncItem] = Field(default_factory=list)
    metrics: list[HealthMetricSyncItem] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# API Schemas: Chat ("Fråga Efterklok")
# ---------------------------------------------------------------------------
class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    text: str


class ChatImageIn(BaseModel):
    data_base64: str = Field(min_length=1, max_length=7_000_000)
    mime_type: str = Field(default="image/webp", max_length=40)


class ChatRequest(BaseModel):
    message: str = Field(default="", max_length=1000)
    history: list[ChatMessage] = Field(default_factory=list, max_length=10)
    images: list[ChatImageIn] = Field(default_factory=list, max_length=2)
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lon: float | None = Field(default=None, ge=-180.0, le=180.0)


class ChatGeminiResponse(BaseModel):
    reply: str = Field(
        description=(
            "Concise, concrete answer in the system prompt's target language based on history, macros/FPU, activities, "
            "and current glucose (following the system prompt's dose-estimate setting), plus optional 1 short follow-up question."
        )
    )
    referenced_meal_ids: list[str] = Field(
        default_factory=list,
        description="Up to 3 most relevant meal IDs from the provided history.",
    )


class ChatOut(BaseModel):
    reply: str
    referenced_meals: list[PastMealRefOut] = Field(default_factory=list)
    current_bg: dict[str, Any] | None = None
    iob_u: float | None = None
    cob_g: float | None = None
    recent_insulin: list[dict[str, Any]] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# API Schemas: Pending Pre-boluses (Inför måltid)
# ---------------------------------------------------------------------------
class PendingBolusCreate(BaseModel):
    insulin_u: float = Field(gt=0, le=50)
    given_at: datetime | None = None
    note: str | None = Field(default=None, max_length=200)


class PendingBolusOut(BaseModel):
    id: UUID
    insulin_u: float
    given_at: datetime
    note: str | None = None
    ns_treatment_id: str | None = None
    nightscout_synced: bool
    meal_id: UUID | None = None
    created_at: datetime


# ---------------------------------------------------------------------------
# API Schemas: Corrections (Flik 4)
# ---------------------------------------------------------------------------
CorrectionKind = Literal["exercise", "insulin", "carbs"]


class CorrectionCreate(BaseModel):
    occurred_at: datetime | None = None
    kind: CorrectionKind
    amount: float = Field(gt=0, le=10000)
    unit: str = Field(min_length=1, max_length=16)
    note: str | None = Field(default=None, max_length=200)
    sync_nightscout: bool = True


class CorrectionOut(BaseModel):
    id: UUID
    occurred_at: datetime
    kind: str
    amount: float
    unit: str
    note: str | None = None
    nightscout_synced: bool
    created_at: datetime


# ---------------------------------------------------------------------------
# API Schemas: Nightscout Current & Health Today
# ---------------------------------------------------------------------------
class NightscoutCurrentOut(BaseModel):
    configured: bool = True
    mmol: float | None = None
    direction: str | None = None
    arrow: str | None = None
    age_min: int | None = None
    stale: bool = False
    iob_u: float | None = None
    cob_g: float | None = None
    target_low: float = 4.0
    target_high: float = 10.0


class HealthTodayOut(BaseModel):
    steps_today: int | None = None
    steps_last_2h: int | None = None
    resting_hr: int | None = None
    resting_hr_baseline: float | None = None
    resting_hr_delta: float | None = None
    sleep_hours: float | None = None
    latest_hr: int | None = None
    last_sync_at: datetime | None = None


# ---------------------------------------------------------------------------
# API Schemas: Pattern Insights ("Doktorsläge", Fas 2D)
# ---------------------------------------------------------------------------
class PatternInsightItem(BaseModel):
    title: str = Field(description="Short pattern headline (3–7 words) in the system prompt's target language.")
    category: Literal["timing", "fpu", "activity", "time_of_day", "health", "general"] = "general"
    observation: str = Field(description="Concrete observation citing numbers from history (1–2 sentences) in the target language.")
    recommendation: str = Field(description="Concrete actionable takeaway (1 sentence) in the target language.")


class PatternInsightsGeminiResponse(BaseModel):
    summary: str = Field(
        description="Short overall summary (2–3 sentences) in the system prompt's target language."
    )
    patterns: list[PatternInsightItem] = Field(
        default_factory=list,
        description="3–5 key recurring patterns (time of day, pre-bolus, FPU >= 2, exercise/steps, sleep/resting HR).",
    )


class TimeOfDayStat(BaseModel):
    bucket: str
    label: str
    total: int
    in_range: int
    avg_tir_pct: int | None = None


class InsightsOut(BaseModel):
    id: UUID
    generated_at: datetime
    meals_analyzed: int
    avg_tir_pct: int | None = None
    summary: str
    patterns: list[PatternInsightItem] = Field(default_factory=list)
    time_of_day_stats: list[TimeOfDayStat] = Field(default_factory=list)
    cached: bool = True
