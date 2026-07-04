-- Migration 005: extend laws catalog for full manifest sync
ALTER TABLE laws ADD COLUMN IF NOT EXISTS canonical_id TEXT;
ALTER TABLE laws ADD COLUMN IF NOT EXISTS domain TEXT;
ALTER TABLE laws ADD COLUMN IF NOT EXISTS instrument_type TEXT;
ALTER TABLE laws ADD COLUMN IF NOT EXISTS issuer TEXT;
ALTER TABLE laws ADD COLUMN IF NOT EXISTS entry_into_force_date DATE;
ALTER TABLE laws ADD COLUMN IF NOT EXISTS end_of_application_date DATE;
ALTER TABLE laws ADD COLUMN IF NOT EXISTS application_note TEXT;
ALTER TABLE laws ADD COLUMN IF NOT EXISTS keywords JSONB;

CREATE INDEX IF NOT EXISTS idx_laws_canonical_id ON laws(canonical_id);
CREATE INDEX IF NOT EXISTS idx_laws_domain ON laws(domain);
CREATE INDEX IF NOT EXISTS idx_laws_summary_en_trgm ON laws USING gin(summary_en gin_trgm_ops);
