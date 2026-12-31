-- Migration 008: Institutional lineage (W3C org:ChangeEvent), blanket effects,
-- persistent pre-Gazette staging queue, and hash-pinned unofficial translation cache.

CREATE TABLE IF NOT EXISTS gov_entities (
    entity_id       TEXT PRIMARY KEY,
    name_ar         TEXT NOT NULL,
    name_en         TEXT NOT NULL,
    entity_type     TEXT NOT NULL DEFAULT 'ministry',
    parent_id       TEXT REFERENCES gov_entities(entity_id),
    active_from     DATE,
    active_to       DATE,
    metadata_json   JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE IF NOT EXISTS entity_change_events (
    event_id                TEXT PRIMARY KEY,
    change_type             TEXT NOT NULL CHECK (
        change_type IN ('merger', 'split', 'rename', 'abolition', 'transfer_of_functions', 'creation')
    ),
    original_entity_id      TEXT REFERENCES gov_entities(entity_id),
    resulting_entity_id     TEXT REFERENCES gov_entities(entity_id),
    authorizing_law_id      TEXT,
    effective_from          DATE NOT NULL,
    note                    TEXT NOT NULL DEFAULT '',
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_entity_change_original ON entity_change_events(original_entity_id);
CREATE INDEX IF NOT EXISTS idx_entity_change_resulting ON entity_change_events(resulting_entity_id);

CREATE TABLE IF NOT EXISTS blanket_effects (
    effect_id               TEXT PRIMARY KEY,
    overriding_law_id       TEXT NOT NULL,
    domain_tag              TEXT NOT NULL,
    effect_type             TEXT NOT NULL CHECK (
        effect_type IN ('repeal_immunity', 'blanket_amendment', 'transfer_of_functions', 'transitional_justice')
    ),
    effective_from          DATE NOT NULL,
    summary_ar              TEXT NOT NULL,
    summary_en              TEXT NOT NULL,
    needs_legal_review      BOOLEAN NOT NULL DEFAULT TRUE,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS staging_candidates (
    candidate_id            TEXT PRIMARY KEY,
    source_tier             INT NOT NULL CHECK (source_tier IN (1, 2, 3)),
    source_name             TEXT NOT NULL,
    source_url              TEXT,
    source_sha256           TEXT,
    proposed_law_id         TEXT,
    title_ar                TEXT NOT NULL,
    instrument_lane         TEXT NOT NULL CHECK (
        instrument_lane IN ('module_a', 'module_b', 'admin_notice', 'unclassified')
    ) DEFAULT 'unclassified',
    status                  TEXT NOT NULL CHECK (
        status IN ('pre_gazette_unverified', 'pending_review', 'approved', 'rejected', 'duplicate_quarantined')
    ) DEFAULT 'pre_gazette_unverified',
    payload_json            JSONB NOT NULL,
    collected_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reviewed_by             TEXT,
    reviewed_at             TIMESTAMPTZ,
    review_note             TEXT
);

CREATE INDEX IF NOT EXISTS idx_staging_status ON staging_candidates(status);

CREATE TABLE IF NOT EXISTS translation_cache (
    law_id                  TEXT NOT NULL,
    article_number          TEXT NOT NULL,
    article_sha256          TEXT NOT NULL,
    target_lang             TEXT NOT NULL CHECK (target_lang IN ('en', 'fr', 'kmr-Latn')),
    glossary_version        TEXT NOT NULL,
    translated_title        TEXT,
    translated_text         TEXT NOT NULL,
    is_authoritative        BOOLEAN NOT NULL DEFAULT FALSE,
    disclaimer              TEXT NOT NULL,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (law_id, article_number, article_sha256, target_lang, glossary_version)
);

-- Seed 2025-2026 transitional ministry lineage (W3C org:ChangeEvent)
INSERT INTO gov_entities (entity_id, name_ar, name_en, entity_type, active_from) VALUES
    ('presidency', 'رئاسة الجمهورية العربية السورية', 'Presidency of the Syrian Arab Republic', 'sovereign', '2025-03-13'),
    ('ministry_of_energy', 'وزارة الطاقة', 'Ministry of Energy', 'ministry', '2025-03-29'),
    ('ministry_of_electricity', 'وزارة الكهرباء (سابقاً)', 'Ministry of Electricity (former)', 'ministry', NULL),
    ('ministry_of_oil', 'وزارة النفط والثروة المعدنية (سابقاً)', 'Ministry of Oil and Mineral Resources (former)', 'ministry', NULL),
    ('ministry_of_water', 'وزارة الموارد المائية (سابقاً)', 'Ministry of Water Resources (former)', 'ministry', NULL),
    ('syrian_petroleum_company', 'الشركة السورية للبترول', 'Syrian Petroleum Company', 'public_corp', '2025-01-01'),
    ('general_petroleum_corp', 'المؤسسة العامة للنفط (سابقاً)', 'General Petroleum Corporation (former)', 'public_corp', NULL),
    ('crossings_and_customs', 'الهيئة العامة للمنافذ البرية والبحرية والجمارك', 'General Authority for Crossings and Customs', 'authority', '2025-01-01'),
    ('syrian_investment_agency', 'هيئة الاستثمار السورية', 'Syrian Investment Authority', 'authority', '2025-01-01')
ON CONFLICT (entity_id) DO NOTHING;

INSERT INTO entity_change_events (event_id, change_type, original_entity_id, resulting_entity_id, authorizing_law_id, effective_from, note) VALUES
    ('chg-energy-elec-2025', 'merger', 'ministry_of_electricity', 'ministry_of_energy', 'PRES-DEC-150-2025', '2025-03-29', 'Electricity mandate merged into Ministry of Energy (Decrees 10 & 150 of 2025)'),
    ('chg-energy-oil-2025', 'merger', 'ministry_of_oil', 'ministry_of_energy', 'PRES-DEC-150-2025', '2025-03-29', 'Oil & Mineral Resources mandate merged into Ministry of Energy (Decrees 10 & 150 of 2025)'),
    ('chg-energy-water-2025', 'merger', 'ministry_of_water', 'ministry_of_energy', 'PRES-DEC-150-2025', '2025-03-29', 'Water Resources mandate merged into Ministry of Energy (Decrees 10 & 150 of 2025)'),
    ('chg-spc-2025', 'transfer_of_functions', 'general_petroleum_corp', 'syrian_petroleum_company', 'PRES-DEC-189-2025', '2025-01-01', 'Reorganized under Syrian Petroleum Company (Decree 189/2025)')
ON CONFLICT (event_id) DO NOTHING;

-- Seed landmark blanket repeal (Law No. 4 of 2026)
INSERT INTO blanket_effects (effect_id, overriding_law_id, domain_tag, effect_type, effective_from, summary_ar, summary_en, needs_legal_review) VALUES
    ('blanket-law-4-2026-immunity', 'LAW-4-2026', 'judicial_review_bar', 'repeal_immunity', '2026-11-25',
     'إلغاء جميع النصوص القانونية التي تحجب حق التقاضي أو تحصّن القرارات الإدارية من الرقابة القضائية.',
     'Repeals all statutory provisions barring the right to litigate or immunizing administrative decisions from judicial review.',
     TRUE)
ON CONFLICT (effect_id) DO NOTHING;
