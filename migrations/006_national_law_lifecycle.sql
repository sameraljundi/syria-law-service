-- ============================================================================
-- Migration 006: National Law Service — Article Versioning, Norm Hierarchy,
--                Amendment DAG, and Hash-Chained WORM Lifecycle Ledger
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";
CREATE EXTENSION IF NOT EXISTS "btree_gist";

-- ── 1. Extend law_status_enum with full durable state machine values ─────────
DO $$ BEGIN
  CREATE TYPE law_status_enum AS ENUM (
    'draft', 'scheduled', 'active', 'modified', 'amended',
    'suspended', 'cancelled', 'repealed', 'replaced', 'unknown'
  );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

ALTER TYPE law_status_enum ADD VALUE IF NOT EXISTS 'scheduled';
ALTER TYPE law_status_enum ADD VALUE IF NOT EXISTS 'modified';
ALTER TYPE law_status_enum ADD VALUE IF NOT EXISTS 'cancelled';
ALTER TYPE law_status_enum ADD VALUE IF NOT EXISTS 'replaced';

-- ── 2. Extend laws aggregate root table with norm hierarchy & entity metadata ─
ALTER TABLE laws ADD COLUMN IF NOT EXISTS canonical_id TEXT;
ALTER TABLE laws ADD COLUMN IF NOT EXISTS domain TEXT;
ALTER TABLE laws ADD COLUMN IF NOT EXISTS instrument_type TEXT NOT NULL DEFAULT 'parliamentary_law';
ALTER TABLE laws ADD COLUMN IF NOT EXISTS authority_rank SMALLINT NOT NULL DEFAULT 90;
ALTER TABLE laws ADD COLUMN IF NOT EXISTS issuing_authority TEXT NOT NULL DEFAULT 'People''s Assembly';
ALTER TABLE laws ADD COLUMN IF NOT EXISTS entry_into_force_date DATE;
ALTER TABLE laws ADD COLUMN IF NOT EXISTS end_of_application_date DATE;
ALTER TABLE laws ADD COLUMN IF NOT EXISTS implementing_entities TEXT[] NOT NULL DEFAULT '{}';
ALTER TABLE laws ADD COLUMN IF NOT EXISTS clearance_level SMALLINT NOT NULL DEFAULT 10;
ALTER TABLE laws ADD COLUMN IF NOT EXISTS summary_ar TEXT;
ALTER TABLE laws ADD COLUMN IF NOT EXISTS keywords JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE laws ADD COLUMN IF NOT EXISTS superseded_by_law_id TEXT;
ALTER TABLE laws ADD COLUMN IF NOT EXISTS aggregate_version INTEGER NOT NULL DEFAULT 1;

CREATE INDEX IF NOT EXISTS idx_laws_implementing_entities
    ON laws USING gin (implementing_entities);
CREATE INDEX IF NOT EXISTS idx_laws_authority_rank
    ON laws (authority_rank DESC);
CREATE INDEX IF NOT EXISTS idx_laws_effective_dates
    ON laws (entry_into_force_date, end_of_application_date);

-- ── 3. Law suspension windows (point-in-time status_as_of reconstruction) ────
CREATE TABLE IF NOT EXISTS law_suspensions (
    id              BIGSERIAL   PRIMARY KEY,
    law_id          TEXT        NOT NULL REFERENCES laws(id) ON DELETE CASCADE,
    effective_from  DATE        NOT NULL,
    effective_to    DATE        CHECK (effective_to IS NULL OR effective_to > effective_from),
    acting_law_id   TEXT        NOT NULL,
    reason          TEXT        NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_law_suspensions_law_id
    ON law_suspensions (law_id, effective_from);

-- ── 4. Logical articles & temporal versioned article states ──────────────────
CREATE TABLE IF NOT EXISTS law_articles (
    law_id          TEXT        NOT NULL REFERENCES laws(id) ON DELETE CASCADE,
    article_number  TEXT        NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (law_id, article_number)
);

CREATE TABLE IF NOT EXISTS law_article_versions (
    law_id                TEXT        NOT NULL,
    article_number        TEXT        NOT NULL,
    version               INTEGER     NOT NULL CHECK (version >= 1),
    title_ar              TEXT,
    title_en              TEXT,
    text_ar               TEXT        NOT NULL,
    text_en               TEXT,
    status                TEXT        NOT NULL CHECK (
                              status IN ('draft', 'scheduled', 'active', 'suspended', 'replaced', 'cancelled')
                          ),
    effective_from        DATE        NOT NULL,
    effective_to          DATE        CHECK (effective_to IS NULL OR effective_to > effective_from),
    valid_range           DATERANGE   GENERATED ALWAYS AS (
                              daterange(effective_from, effective_to, '[)')
                          ) STORED,
    enacted_by_law_id     TEXT        NOT NULL,
    superseded_by_law_id  TEXT,
    amendment_note        TEXT,
    content_hash          CHAR(64)    NOT NULL,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (law_id, article_number, version),
    FOREIGN KEY (law_id, article_number)
        REFERENCES law_articles (law_id, article_number) ON DELETE CASCADE,
    CONSTRAINT excl_article_version_no_overlap
        EXCLUDE USING gist (
            law_id WITH =,
            article_number WITH =,
            valid_range WITH &&
        ) WHERE (status <> 'draft')
);

CREATE INDEX IF NOT EXISTS idx_article_versions_valid_range
    ON law_article_versions USING gist (valid_range);
CREATE INDEX IF NOT EXISTS idx_article_versions_lookup
    ON law_article_versions (law_id, article_number, effective_from);
CREATE INDEX IF NOT EXISTS idx_article_versions_fts_ar
    ON law_article_versions USING gin (
        to_tsvector('arabic', coalesce(title_ar, '') || ' ' || text_ar)
    );
CREATE INDEX IF NOT EXISTS idx_article_versions_fts_en
    ON law_article_versions USING gin (
        to_tsvector('english', coalesce(title_en, '') || ' ' || coalesce(text_en, ''))
    );

-- ── 5. Directed legislative relationships (Amendment / Repeal / Supersede DAG)
CREATE TABLE IF NOT EXISTS law_relations (
    source_law_id   TEXT        NOT NULL,
    target_law_id   TEXT        NOT NULL,
    relation_type   TEXT        NOT NULL CHECK (
                        relation_type IN ('amends', 'repeals', 'supersedes', 'suspends', 'implements', 'refers_to')
                    ),
    effective_date  DATE        NOT NULL,
    target_articles TEXT[]      NOT NULL DEFAULT '{}',
    note            TEXT        NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (source_law_id <> target_law_id),
    PRIMARY KEY (source_law_id, target_law_id, relation_type, effective_date)
);

CREATE INDEX IF NOT EXISTS idx_law_relations_source
    ON law_relations (source_law_id, effective_date);
CREATE INDEX IF NOT EXISTS idx_law_relations_target
    ON law_relations (target_law_id, effective_date);

-- ── 6. DB-backed normalized alias index (eliminates manifest file dependency) ─
CREATE TABLE IF NOT EXISTS law_aliases (
    normalized_alias TEXT        PRIMARY KEY,
    law_id           TEXT        NOT NULL REFERENCES laws(id) ON DELETE CASCADE,
    raw_alias        TEXT        NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_law_aliases_law_id
    ON law_aliases (law_id);

-- ── 7. Append-only WORM hash-chained lifecycle audit ledger ──────────────────
CREATE TABLE IF NOT EXISTS law_lifecycle_events (
    seq                   BIGINT      PRIMARY KEY CHECK (seq >= 1),
    event_id              TEXT        NOT NULL UNIQUE,
    law_id                TEXT        NOT NULL,
    event_type            TEXT        NOT NULL,
    occurred_at           TIMESTAMPTZ NOT NULL,
    effective_date        DATE        NOT NULL,
    actor_id              TEXT        NOT NULL,
    from_status           TEXT,
    to_status             TEXT        NOT NULL,
    acting_law_id         TEXT,
    article_number        TEXT,
    article_version       INTEGER,
    implementing_entities TEXT[]      NOT NULL DEFAULT '{}',
    reason                TEXT        NOT NULL DEFAULT '',
    metadata              JSONB       NOT NULL DEFAULT '{}'::jsonb,
    prev_hash             CHAR(64)    NOT NULL,
    event_hash            CHAR(64)    NOT NULL UNIQUE
);

CREATE INDEX IF NOT EXISTS idx_lifecycle_events_law_seq
    ON law_lifecycle_events (law_id, seq ASC);
CREATE INDEX IF NOT EXISTS idx_lifecycle_events_entities
    ON law_lifecycle_events USING gin (implementing_entities);

CREATE OR REPLACE FUNCTION prevent_worm_ledger_mutation()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'WORM violation: law_lifecycle_events is strictly append-only (% forbidden)', TG_OP;
END;
$$;

DROP TRIGGER IF EXISTS trg_worm_law_lifecycle_events ON law_lifecycle_events;
CREATE TRIGGER trg_worm_law_lifecycle_events
    BEFORE UPDATE OR DELETE ON law_lifecycle_events
    FOR EACH ROW EXECUTE FUNCTION prevent_worm_ledger_mutation();

-- ── 8. Signed air-gapped snapshot release registry ───────────────────────────
CREATE TABLE IF NOT EXISTS snapshot_releases (
    release_id        TEXT        PRIMARY KEY,
    schema_version    TEXT        NOT NULL,
    ledger_tip_seq    BIGINT      NOT NULL,
    ledger_tip_hash   CHAR(64)    NOT NULL,
    manifest_sha256   CHAR(64)    NOT NULL,
    signature_ed25519 TEXT        NOT NULL,
    signer_key_id     TEXT        NOT NULL,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
