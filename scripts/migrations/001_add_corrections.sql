-- Idempotent migrering: lägger till tabellen corrections
CREATE TABLE IF NOT EXISTS corrections (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    kind TEXT NOT NULL CHECK (kind IN ('exercise', 'insulin', 'carbs')),
    amount DOUBLE PRECISION NOT NULL,
    unit TEXT NOT NULL,
    note TEXT,
    nightscout_synced BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_corrections_occurred_at ON corrections (occurred_at DESC);
