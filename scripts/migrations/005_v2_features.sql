-- Migrering 005: Komponenter på måltider, unik nyckel på health_metrics, och cache för mönsteranalys
-- Idempotent: säker att köra flera gånger.

-- 1. Komponentuppdelning på måltider (Fas 2A: FPU & delkomponenter)
ALTER TABLE meals
    ADD COLUMN IF NOT EXISTS components JSONB NOT NULL DEFAULT '[]'::jsonb;

-- 2. Säker unik nyckel för dubblettfri UPSERT på health_metrics (oavsett source-namn)
DELETE FROM health_metrics a
USING health_metrics b
WHERE a.ctid < b.ctid
  AND a.metric_type = b.metric_type
  AND a.period_start = b.period_start;

CREATE UNIQUE INDEX IF NOT EXISTS uq_health_metrics_type_period_start
    ON health_metrics (metric_type, period_start);

-- 3. Cache-tabell för mönsteranalys ("Doktorsläge", Fas 2D)
CREATE TABLE IF NOT EXISTS insights_cache (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    generated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    meals_analyzed SMALLINT NOT NULL DEFAULT 0,
    avg_tir_pct SMALLINT,
    payload JSONB NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_insights_cache_generated_at
    ON insights_cache (generated_at DESC);
