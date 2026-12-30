-- Idempotent migrering: spårar Nightscout-synkstatus för måltidskolhydrater och korrigeringar
ALTER TABLE meals ADD COLUMN IF NOT EXISTS ns_carbs_synced BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE corrections ADD COLUMN IF NOT EXISTS sync_wanted BOOLEAN NOT NULL DEFAULT FALSE;
