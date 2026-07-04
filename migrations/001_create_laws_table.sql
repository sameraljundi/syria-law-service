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

-- ── Seed data — key Syrian laws ──────────────────────────────
INSERT INTO laws (id, law_number, title_ar, title_en, year, status, issuer_type, scope, summary_en) VALUES
  ('LAW-10-2018',    'Law 10/2018',     'قانون ١٠ لعام ٢٠١٨',          'Property/HLP Law 10/2018',              2018, 'active',  'legislative',        '{property,civil,hlp}',           'Allows creation of re-development zones; widely criticised for forced displacement.'),
  ('LAW-18-2021',    'Law 18/2021',     'قانون الاستثمار رقم ١٨ لعام ٢٠٢١', 'Investment Law 18/2021',            2021, 'active',  'legislative',        '{investment,commercial,tax}',    '10-year tax exemptions for qualifying investors; replaces Law 10/2011.'),
  ('LAW-15-2021',    'Law 15/2021',     'قانون الإدارة المحلية',         'Local Administration Law 15/2021',     2021, 'active',  'legislative',        '{administrative,municipal}',     'Restructures local council powers and service delivery mandates.'),
  ('DECREE-36-2022', 'Decree 36/2022',  'المرسوم ٣٦ لعام ٢٠٢٢',         'Free Zone Decree 36/2022',             2022, 'active',  'decree',             '{investment,tax,commercial}',    'Establishes free economic zones in Sheikh Najjar and Adra industrial cities.'),
  ('LAW-5-2016',     'Law 5/2016',      'قانون الشراكة بين القطاعين',   'PPP Law 5/2016',                       2016, 'active',  'legislative',        '{infrastructure,investment}',    'Framework for public-private partnership concession contracts.'),
  ('LAW-16-2008',    'Law 16/2008',     'قانون التعاونيات',              'Cooperatives Law 16/2008',             2008, 'active',  'legislative',        '{commercial,agricultural}',      'Governs formation and governance of cooperative entities.'),
  ('DECREE-15-2007', 'Decree 15/2007',  'مرسوم التمويل متناهي الصغر',   'Microfinance Decree 15/2007',          2007, 'active',  'decree',             '{financial,banking}',            'Authorises microfinance institutions under Central Bank supervision.'),
  ('LAW-24-2010',    'Law 24/2010',     'قانون ضريبة الدخل',             'Income Tax Law 24/2010',               2010, 'amended', 'legislative',        '{tax,financial}',                'Progressive income tax on individuals and corporations; amended 2019.'),
  ('LAW-41-2005',    'Law 41/2005',     'قانون مصرف سوريا المركزي',      'Central Bank of Syria Law 41/2005',    2005, 'active',  'legislative',        '{banking,financial}',            'Establishes CBS independence, monetary policy, banking supervision.'),
  ('LAW-11-2011',    'Law 11/2011',     'قانون الاستثمار ١١ لعام ٢٠١١', 'Investment Law 11/2011 (superseded)', 2011, 'repealed','legislative',        '{investment,commercial}',        'Superseded by Law 18/2021.')
ON CONFLICT (id) DO UPDATE SET
    title_en   = EXCLUDED.title_en,
    summary_en = EXCLUDED.summary_en,
    updated_at = now();

-- Amendment relationships
INSERT INTO law_amendments (parent_law_id, amending_law_id, effective_date, note_en) VALUES
  ('LAW-11-2011', 'LAW-18-2021', '2021-07-01', 'Law 18/2021 repealed and replaced Law 11/2011')
ON CONFLICT DO NOTHING;
