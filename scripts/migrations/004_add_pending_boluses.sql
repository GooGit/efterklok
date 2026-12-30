-- Skapar tabell för väntande förbolusar (loggade inför måltid i "Fråga Efterklok")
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
