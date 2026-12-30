-- Efterklok PostgreSQL Schema
-- Kör som superuser eller databasägare: psql -d efterklok -f scripts/init_db.sql

CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- 1. MÅLTIDER
CREATE TABLE IF NOT EXISTS meals (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    eaten_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    image_path TEXT NOT NULL,
    extra_image_paths TEXT[] NOT NULL DEFAULT '{}',
    user_note TEXT,
    lat DOUBLE PRECISION,
    lon DOUBLE PRECISION,
    place_label TEXT,

    -- AI Bildanalys (sparas direkt vid uppladdning)
    dish_name TEXT NOT NULL,
    carbs_g SMALLINT NOT NULL,
    fat_g SMALLINT NOT NULL,
    protein_g SMALLINT NOT NULL,
    absorption_speed VARCHAR(24) NOT NULL DEFAULT 'medium', -- 'fast', 'medium', 'slow_fat_protein'
    components JSONB NOT NULL DEFAULT '[]'::jsonb,
    tags TEXT[] NOT NULL DEFAULT '{}',
    initial_advice TEXT,
    matched_meal_ids UUID[] NOT NULL DEFAULT '{}',

    -- Direktloggat insulin från Flik 1 -> Nightscout
    logged_insulin_u NUMERIC(4,2),
    logged_insulin_at TIMESTAMPTZ,
    ns_treatment_id VARCHAR(64),
    ns_carbs_synced BOOLEAN NOT NULL DEFAULT FALSE,

    -- Utfallsdata från Nightscout (fylls i av nattjobbet)
    eval_status VARCHAR(24) NOT NULL DEFAULT 'pending',
    -- 'pending', 'in_range', 'high_early', 'late_rise', 'low', 'rollercoaster', 'incomplete_data'

    bg_start NUMERIC(4,1),
    bg_peak NUMERIC(4,1),
    bg_peak_min SMALLINT,
    bg_nadir NUMERIC(4,1),
    bg_nadir_min SMALLINT,
    bg_end NUMERIC(4,1),
    tir_5h_pct SMALLINT,
    insulin_total_u NUMERIC(4,2),

    curve_data JSONB,
    ai_lesson TEXT,
    evaluated_at TIMESTAMPTZ,
    eval_retries SMALLINT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 2. AKTIVITETER (Flik 2 + Snabbval från Flik 1 + Framtida klocksynk)
CREATE TABLE IF NOT EXISTS activities (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    activity_type VARCHAR(32) NOT NULL,          -- 'gym', 'walk', 'cycling', 'running', 'other'
    started_at TIMESTAMPTZ NOT NULL,
    duration_min SMALLINT NOT NULL DEFAULT 60,
    intensity VARCHAR(16) NOT NULL DEFAULT 'moderate', -- 'low', 'moderate', 'high'
    note TEXT,

    -- Framtidssäkrade fält för klocka / Health Connect / Strava
    distance_km NUMERIC(5,2),
    avg_hr SMALLINT,
    max_hr SMALLINT,
    calories_kcal SMALLINT,
    steps INTEGER,

    source VARCHAR(16) NOT NULL DEFAULT 'manual', -- 'manual', 'meal_quick', 'sync'
    external_id VARCHAR(128),
    meal_id UUID REFERENCES meals(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT uq_activities_external UNIQUE (source, external_id)
);

-- 3. HÄLSODATA / STEG & PULS (Framtidssäkring)
CREATE TABLE IF NOT EXISTS health_metrics (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    metric_type VARCHAR(32) NOT NULL,            -- 'steps_hourly', 'steps_daily', 'resting_hr', 'hr_avg', 'sleep_hours'
    period_start TIMESTAMPTZ NOT NULL,
    period_end TIMESTAMPTZ NOT NULL,
    value NUMERIC(10,2) NOT NULL,
    source VARCHAR(32) NOT NULL DEFAULT 'sync',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT uq_health_metric_period UNIQUE (metric_type, period_start, source)
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_health_metrics_type_period_start
    ON health_metrics (metric_type, period_start);

-- Index
CREATE INDEX IF NOT EXISTS idx_meals_eaten_at ON meals (eaten_at DESC);
CREATE INDEX IF NOT EXISTS idx_meals_tags ON meals USING GIN (tags);
CREATE INDEX IF NOT EXISTS idx_meals_eval_status ON meals (eval_status);
CREATE INDEX IF NOT EXISTS idx_meals_search_trgm ON meals USING GIN (dish_name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_meals_unsynced_insulin ON meals (logged_insulin_at)
    WHERE logged_insulin_u IS NOT NULL AND ns_treatment_id IS NULL;
CREATE INDEX IF NOT EXISTS idx_meals_location ON meals (lat, lon)
    WHERE lat IS NOT NULL AND lon IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_activities_started_at ON activities (started_at DESC);
CREATE INDEX IF NOT EXISTS idx_activities_meal_id ON activities (meal_id) WHERE meal_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_health_metrics_period ON health_metrics (metric_type, period_start DESC);

-- 4. KORRIGERINGAR (Flik 4: oplanerad motion, extra insulin, godis/snabba KH)
CREATE TABLE IF NOT EXISTS corrections (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    kind TEXT NOT NULL CHECK (kind IN ('exercise', 'insulin', 'carbs')),
    amount DOUBLE PRECISION NOT NULL,
    unit TEXT NOT NULL,
    note TEXT,
    sync_wanted BOOLEAN NOT NULL DEFAULT FALSE,
    nightscout_synced BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_corrections_occurred_at ON corrections (occurred_at DESC);

-- 5. VÄNTANDE FÖRBOLUSAR (loggade inför måltid, kopplas till nästa måltidsbild)
CREATE TABLE IF NOT EXISTS pending_boluses (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    insulin_u NUMERIC(4,2) NOT NULL,
    given_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    note TEXT,
    ns_treatment_id VARCHAR(64),
    nightscout_synced BOOLEAN NOT NULL DEFAULT FALSE,
    meal_id UUID REFERENCES meals(id) ON DELETE SET NULL,
    dismissed BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_pending_boluses_given_at ON pending_boluses (given_at DESC);

-- 6. CACHE FÖR MÖNSTERANALYS ("Doktorsläge")
CREATE TABLE IF NOT EXISTS insights_cache (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    generated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    meals_analyzed SMALLINT NOT NULL DEFAULT 0,
    avg_tir_pct SMALLINT,
    payload JSONB NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_insights_cache_generated_at ON insights_cache (generated_at DESC);
