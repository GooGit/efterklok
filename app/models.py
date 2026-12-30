import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, DateTime, Double, ForeignKey, Index, Integer, Numeric, SmallInteger, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Meal(Base):
    __tablename__ = "meals"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    eaten_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    image_path: Mapped[str] = mapped_column(Text, nullable=False)
    extra_image_paths: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list, server_default=text("'{}'")
    )
    user_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    lat: Mapped[float | None] = mapped_column(Double, nullable=True)
    lon: Mapped[float | None] = mapped_column(Double, nullable=True)
    place_label: Mapped[str | None] = mapped_column(Text, nullable=True)

    # AI Bildanalys
    dish_name: Mapped[str] = mapped_column(Text, nullable=False)
    carbs_g: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    fat_g: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    protein_g: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    absorption_speed: Mapped[str] = mapped_column(String(24), nullable=False, default="medium")
    components: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    tags: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    initial_advice: Mapped[str | None] = mapped_column(Text, nullable=True)
    matched_meal_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)), nullable=False, default=list)

    # Direktloggat insulin från Flik 1 -> Nightscout
    logged_insulin_u: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)
    logged_insulin_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ns_treatment_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ns_carbs_synced: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    # Utfallsdata från Nightscout (nattjobbet)
    eval_status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    bg_start: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    bg_peak: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    bg_peak_min: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    bg_nadir: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    bg_nadir_min: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    bg_end: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    tir_5h_pct: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    insulin_total_u: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)

    curve_data: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    ai_lesson: Mapped[str | None] = mapped_column(Text, nullable=True)
    evaluated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    eval_retries: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    activities: Mapped[list["Activity"]] = relationship("Activity", back_populates="meal")


class Activity(Base):
    __tablename__ = "activities"
    __table_args__ = (UniqueConstraint("source", "external_id", name="uq_activities_external"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    activity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duration_min: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=60)
    intensity: Mapped[str] = mapped_column(String(16), nullable=False, default="moderate")
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Framtidssäkrade fält för klocka / Health Connect / Strava
    distance_km: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    avg_hr: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    max_hr: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    calories_kcal: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    steps: Mapped[int | None] = mapped_column(Integer, nullable=True)

    source: Mapped[str] = mapped_column(String(16), nullable=False, default="manual")
    external_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    meal_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("meals.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    meal: Mapped["Meal | None"] = relationship("Meal", back_populates="activities")


class HealthMetric(Base):
    __tablename__ = "health_metrics"
    __table_args__ = (
        UniqueConstraint("metric_type", "period_start", "source", name="uq_health_metric_period"),
        Index("uq_health_metrics_type_period_start", "metric_type", "period_start", unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    metric_type: Mapped[str] = mapped_column(String(32), nullable=False)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    value: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="sync")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class Correction(Base):
    __tablename__ = "corrections"
    __table_args__ = (Index("idx_corrections_occurred_at", "occurred_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    kind: Mapped[str] = mapped_column(Text, nullable=False)  # 'exercise', 'insulin', 'carbs'
    amount: Mapped[float] = mapped_column(Double, nullable=False)
    unit: Mapped[str] = mapped_column(Text, nullable=False)  # 'reps', 'min', 'U', 'g'
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    sync_wanted: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    nightscout_synced: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PendingBolus(Base):
    __tablename__ = "pending_boluses"
    __table_args__ = (Index("idx_pending_boluses_given_at", "given_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    insulin_u: Mapped[Decimal] = mapped_column(Numeric(4, 2), nullable=False)
    given_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    ns_treatment_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    nightscout_synced: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    meal_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("meals.id", ondelete="SET NULL"), nullable=True
    )
    dismissed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class InsightsCache(Base):
    __tablename__ = "insights_cache"
    __table_args__ = (Index("idx_insights_cache_generated_at", "generated_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    meals_analyzed: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    avg_tir_pct: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
