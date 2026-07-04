-- Migration 003: canonical_id on laws (manifest sync)
ALTER TABLE laws ADD COLUMN IF NOT EXISTS canonical_id TEXT;
CREATE INDEX IF NOT EXISTS idx_laws_canonical_id ON laws(canonical_id);
