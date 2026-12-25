-- Migration 007: keep each law's own alias list, so that a law read back from Postgres
-- equals the law that was saved. `law_aliases` also holds generated citation forms.
ALTER TABLE laws ADD COLUMN IF NOT EXISTS aliases JSONB;
