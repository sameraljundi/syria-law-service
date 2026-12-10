-- ============================================================================
-- SQLite Schema for National Law Service (Local Dev, Unit Tests & Offline Snapshots)
-- ============================================================================

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS laws (
    id                      TEXT    PRIMARY KEY,
    canonical_id            TEXT    NOT NULL,
    law_number              TEXT    NOT NULL,
    title_ar                TEXT    NOT NULL,
    title_en                TEXT,
    year                    INTEGER NOT NULL CHECK (year BETWEEN 1900 AND 2100),
    instrument_type         TEXT    NOT NULL,
    authority_rank          INTEGER NOT NULL,
    issuing_authority       TEXT    NOT NULL,
    status                  TEXT    NOT NULL CHECK (
                                status IN ('draft', 'scheduled', 'active', 'modified', 'suspended', 'cancelled', 'replaced')
                            ),
    entry_into_force_date   TEXT    NOT NULL,
    end_of_application_date TEXT,
    domains_json            TEXT    NOT NULL DEFAULT '["general"]',
    implementing_entities   TEXT    NOT NULL DEFAULT '[]',
    clearance_level         INTEGER NOT NULL DEFAULT 10,
    summary_ar              TEXT,
    summary_en              TEXT,
    keywords_json           TEXT    NOT NULL DEFAULT '[]',
    aliases_json            TEXT    NOT NULL DEFAULT '[]',
    superseded_by_law_id    TEXT,
    aggregate_version       INTEGER NOT NULL DEFAULT 1,
    updated_at              TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    CHECK (end_of_application_date IS NULL OR end_of_application_date > entry_into_force_date)
);

CREATE INDEX IF NOT EXISTS idx_sqlite_laws_rank
    ON laws (authority_rank DESC, year DESC);
CREATE INDEX IF NOT EXISTS idx_sqlite_laws_status
    ON laws (status);

CREATE TABLE IF NOT EXISTS law_suspensions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    law_id          TEXT    NOT NULL REFERENCES laws(id) ON DELETE CASCADE,
    effective_from  TEXT    NOT NULL,
    effective_to    TEXT,
    acting_law_id   TEXT    NOT NULL,
    reason          TEXT    NOT NULL DEFAULT '',
    CHECK (effective_to IS NULL OR effective_to > effective_from)
);

CREATE INDEX IF NOT EXISTS idx_sqlite_suspensions_law
    ON law_suspensions (law_id, effective_from);

CREATE TABLE IF NOT EXISTS law_articles (
    law_id          TEXT NOT NULL REFERENCES laws(id) ON DELETE CASCADE,
    article_number  TEXT NOT NULL,
    PRIMARY KEY (law_id, article_number)
);

CREATE TABLE IF NOT EXISTS law_article_versions (
    law_id                TEXT    NOT NULL,
    article_number        TEXT    NOT NULL,
    version               INTEGER NOT NULL CHECK (version >= 1),
    title_ar              TEXT,
    title_en              TEXT,
    text_ar               TEXT    NOT NULL,
    text_en               TEXT,
    status                TEXT    NOT NULL CHECK (
                              status IN ('draft', 'scheduled', 'active', 'suspended', 'replaced', 'cancelled')
                          ),
    effective_from        TEXT    NOT NULL,
    effective_to          TEXT,
    enacted_by_law_id     TEXT    NOT NULL,
    superseded_by_law_id  TEXT,
    amendment_note        TEXT,
    content_hash          TEXT    NOT NULL,
    CHECK (effective_to IS NULL OR effective_to > effective_from),
    PRIMARY KEY (law_id, article_number, version),
    FOREIGN KEY (law_id, article_number)
        REFERENCES law_articles (law_id, article_number) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_sqlite_article_versions_temporal
    ON law_article_versions (law_id, article_number, effective_from, effective_to);

-- DB-enforced half-open [effective_from, effective_to) non-overlap triggers
CREATE TRIGGER IF NOT EXISTS trg_article_version_no_overlap_ins
BEFORE INSERT ON law_article_versions
WHEN NEW.status <> 'draft'
BEGIN
    SELECT RAISE(ABORT, 'Temporal overlap in law_article_versions')
    WHERE EXISTS (
        SELECT 1
        FROM law_article_versions existing
        WHERE existing.law_id = NEW.law_id
          AND existing.article_number = NEW.article_number
          AND existing.version <> NEW.version
          AND existing.status <> 'draft'
          AND (existing.effective_to IS NULL OR NEW.effective_from < existing.effective_to)
          AND (NEW.effective_to IS NULL OR existing.effective_from < NEW.effective_to)
    );
END;

CREATE TRIGGER IF NOT EXISTS trg_article_version_no_overlap_upd
BEFORE UPDATE ON law_article_versions
WHEN NEW.status <> 'draft'
BEGIN
    SELECT RAISE(ABORT, 'Temporal overlap in law_article_versions')
    WHERE EXISTS (
        SELECT 1
        FROM law_article_versions existing
        WHERE existing.law_id = NEW.law_id
          AND existing.article_number = NEW.article_number
          AND existing.version <> NEW.version
          AND existing.status <> 'draft'
          AND (existing.effective_to IS NULL OR NEW.effective_from < existing.effective_to)
          AND (NEW.effective_to IS NULL OR existing.effective_from < NEW.effective_to)
    );
END;

-- Bilingual Arabic/English FTS5 index automatically synchronized via triggers
CREATE VIRTUAL TABLE IF NOT EXISTS law_article_versions_fts USING fts5(
    law_id UNINDEXED,
    article_number UNINDEXED,
    version UNINDEXED,
    title_ar,
    title_en,
    text_ar,
    text_en,
    tokenize = 'unicode61'
);

CREATE TRIGGER IF NOT EXISTS trg_article_fts_ins
AFTER INSERT ON law_article_versions
BEGIN
    INSERT INTO law_article_versions_fts (
        rowid, law_id, article_number, version, title_ar, title_en, text_ar, text_en
    ) VALUES (
        NEW.rowid,
        NEW.law_id,
        NEW.article_number,
        NEW.version,
        coalesce(NEW.title_ar, ''),
        coalesce(NEW.title_en, ''),
        NEW.text_ar,
        coalesce(NEW.text_en, '')
    );
END;

CREATE TRIGGER IF NOT EXISTS trg_article_fts_upd
AFTER UPDATE ON law_article_versions
BEGIN
    DELETE FROM law_article_versions_fts WHERE rowid = OLD.rowid;
    INSERT INTO law_article_versions_fts (
        rowid, law_id, article_number, version, title_ar, title_en, text_ar, text_en
    ) VALUES (
        NEW.rowid,
        NEW.law_id,
        NEW.article_number,
        NEW.version,
        coalesce(NEW.title_ar, ''),
        coalesce(NEW.title_en, ''),
        NEW.text_ar,
        coalesce(NEW.text_en, '')
    );
END;

CREATE TRIGGER IF NOT EXISTS trg_article_fts_del
AFTER DELETE ON law_article_versions
BEGIN
    DELETE FROM law_article_versions_fts WHERE rowid = OLD.rowid;
END;

CREATE TABLE IF NOT EXISTS law_relations (
    source_law_id   TEXT NOT NULL,
    target_law_id   TEXT NOT NULL,
    relation_type   TEXT NOT NULL CHECK (
                        relation_type IN ('amends', 'repeals', 'supersedes', 'suspends', 'implements', 'refers_to')
                    ),
    effective_date  TEXT NOT NULL,
    target_articles TEXT NOT NULL DEFAULT '[]',
    note            TEXT NOT NULL DEFAULT '',
    CHECK (source_law_id <> target_law_id),
    PRIMARY KEY (source_law_id, target_law_id, relation_type, effective_date)
);

CREATE INDEX IF NOT EXISTS idx_sqlite_relations_source
    ON law_relations (source_law_id, effective_date);
CREATE INDEX IF NOT EXISTS idx_sqlite_relations_target
    ON law_relations (target_law_id, effective_date);

CREATE TABLE IF NOT EXISTS law_aliases (
    normalized_alias TEXT PRIMARY KEY,
    law_id           TEXT NOT NULL REFERENCES laws(id) ON DELETE CASCADE,
    raw_alias        TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_sqlite_aliases_law_id
    ON law_aliases (law_id);

-- Append-only WORM hash-chained lifecycle audit ledger
CREATE TABLE IF NOT EXISTS law_lifecycle_events (
    seq                   INTEGER PRIMARY KEY CHECK (seq >= 1),
    event_id              TEXT    NOT NULL UNIQUE,
    law_id                TEXT    NOT NULL,
    event_type            TEXT    NOT NULL,
    occurred_at           TEXT    NOT NULL,
    effective_date        TEXT    NOT NULL,
    actor_id              TEXT    NOT NULL,
    from_status           TEXT,
    to_status             TEXT    NOT NULL,
    acting_law_id         TEXT,
    article_number        TEXT,
    article_version       INTEGER,
    implementing_entities TEXT    NOT NULL DEFAULT '[]',
    reason                TEXT    NOT NULL DEFAULT '',
    metadata_json         TEXT    NOT NULL DEFAULT '{}',
    prev_hash             TEXT    NOT NULL,
    event_hash            TEXT    NOT NULL UNIQUE
);

CREATE INDEX IF NOT EXISTS idx_sqlite_events_law_seq
    ON law_lifecycle_events (law_id, seq ASC);

CREATE TRIGGER IF NOT EXISTS trg_worm_events_no_update
BEFORE UPDATE ON law_lifecycle_events
BEGIN
    SELECT RAISE(ABORT, 'WORM violation: law_lifecycle_events is strictly append-only (UPDATE forbidden)');
END;

CREATE TRIGGER IF NOT EXISTS trg_worm_events_no_delete
BEFORE DELETE ON law_lifecycle_events
BEGIN
    SELECT RAISE(ABORT, 'WORM violation: law_lifecycle_events is strictly append-only (DELETE forbidden)');
END;

CREATE TABLE IF NOT EXISTS snapshot_releases (
    release_id        TEXT    PRIMARY KEY,
    schema_version    TEXT    NOT NULL,
    ledger_tip_seq    INTEGER NOT NULL,
    ledger_tip_hash   TEXT    NOT NULL,
    manifest_sha256   TEXT    NOT NULL,
    signature_ed25519 TEXT    NOT NULL,
    signer_key_id     TEXT    NOT NULL,
    created_at        TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
