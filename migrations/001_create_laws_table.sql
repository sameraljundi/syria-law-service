-- ============================================================
-- Migration 001: laws table
-- Stores Syrian laws 1920–2026 with full metadata.
-- ============================================================

CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";  -- trigram search

-- ── Enum types ───────────────────────────────────────────────
DO $$ BEGIN
  CREATE TYPE law_status_enum AS ENUM (
    'active', 'amended', 'repealed', 'suspended', 'draft', 'unknown'
  );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
  CREATE TYPE issuer_type_enum AS ENUM (
    'legislative', 'decree', 'regulation', 'circular', 'ministerial_order', 'unknown'
  );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

-- ── Main laws table ──────────────────────────────────────────
CREATE TABLE IF NOT EXISTS laws (
    id              TEXT         PRIMARY KEY,           -- e.g. LAW-10-2018
    law_number      TEXT         NOT NULL,              -- e.g. "Law 10/2018"
    title_ar        TEXT         NOT NULL,
    title_en        TEXT,
    year            SMALLINT     NOT NULL CHECK (year BETWEEN 1920 AND 2030),
    status          law_status_enum NOT NULL DEFAULT 'active',
    issuer_type     issuer_type_enum NOT NULL DEFAULT 'legislative',
    scope           TEXT[]       NOT NULL DEFAULT '{}', -- e.g. {property,civil}
    full_text_url   TEXT,
    summary_en      TEXT,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- ── Amendments join table ────────────────────────────────────
CREATE TABLE IF NOT EXISTS law_amendments (
    parent_law_id   TEXT NOT NULL REFERENCES laws(id) ON DELETE CASCADE,
    amending_law_id TEXT NOT NULL REFERENCES laws(id) ON DELETE CASCADE,
    effective_date  DATE,
    note_en         TEXT,
    PRIMARY KEY (parent_law_id, amending_law_id)
);

-- ── Indexes ──────────────────────────────────────────────────
CREATE INDEX IF NOT EXISTS idx_laws_year        ON laws(year);
CREATE INDEX IF NOT EXISTS idx_laws_status      ON laws(status);
CREATE INDEX IF NOT EXISTS idx_laws_scope       ON laws USING gin(scope);
CREATE INDEX IF NOT EXISTS idx_laws_title_ar_trgm ON laws USING gin(title_ar gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_laws_title_en_trgm ON laws USING gin(title_en gin_trgm_ops);

-- ── Auto-update updated_at ───────────────────────────────────
CREATE OR REPLACE FUNCTION update_updated_at()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at = now(); RETURN NEW; END;
$$;

DROP TRIGGER IF EXISTS trg_laws_updated_at ON laws;
CREATE TRIGGER trg_laws_updated_at
    BEFORE UPDATE ON laws
    FOR EACH ROW EXECUTE FUNCTION update_updated_at();
