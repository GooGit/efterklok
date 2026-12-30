-- Idempotent migrering: stöd för flera foton per måltid
ALTER TABLE meals ADD COLUMN IF NOT EXISTS extra_image_paths TEXT[] NOT NULL DEFAULT '{}';
