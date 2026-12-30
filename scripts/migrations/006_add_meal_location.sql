-- Migrering 006: Platsminne ("Samma restaurang") på måltider (Fas 2C)
-- Idempotent: säker att köra flera gånger.

ALTER TABLE meals
    ADD COLUMN IF NOT EXISTS lat DOUBLE PRECISION,
    ADD COLUMN IF NOT EXISTS lon DOUBLE PRECISION,
    ADD COLUMN IF NOT EXISTS place_label TEXT;

CREATE INDEX IF NOT EXISTS idx_meals_location
    ON meals (lat, lon)
    WHERE lat IS NOT NULL AND lon IS NOT NULL;
