-- ============================================================
-- Migration 003: extend enums to match Python schemas.py
-- Safe to run multiple times (IF NOT EXISTS guards).
-- ============================================================

-- ── law_status_enum: add 'extended' for future use ───────────
-- (Python LawStatus.EXTENDED removed; DB gets it for forward compat)
-- Not adding — keeping DB and Python in sync: UNKNOWN is sufficient.

-- ── issuer_type_enum: add values present in Python but missing in DB ─
ALTER TYPE issuer_type_enum ADD VALUE IF NOT EXISTS 'ministerial';
ALTER TYPE issuer_type_enum ADD VALUE IF NOT EXISTS 'presidential';
ALTER TYPE issuer_type_enum ADD VALUE IF NOT EXISTS 'municipal';

-- ── opportunity_size_enum: add Python-only sizes ─────────────
ALTER TYPE opportunity_size_enum ADD VALUE IF NOT EXISTS 'border_zone';
ALTER TYPE opportunity_size_enum ADD VALUE IF NOT EXISTS 'heavy_infrastructure';

-- ── opportunity_sector_enum: add missing sectors ─────────────
-- (DB already has technology/energy/healthcare/education — Python now matches)
-- Add 'services' which is in Python but not DB
ALTER TYPE opportunity_sector_enum ADD VALUE IF NOT EXISTS 'services';

-- ── law_status_enum: DB has 'unknown', Python now matches ────
-- No action needed.

-- ── Verify ───────────────────────────────────────────────────
DO $$
BEGIN
  RAISE NOTICE 'Migration 003 complete — enums extended.';
END $$;
