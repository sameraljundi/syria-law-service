-- ============================================================
-- Migration 002: opportunities table
-- Investment opportunity cards for the Investment Assistant.
-- ============================================================

DO $$ BEGIN
  CREATE TYPE opportunity_size_enum AS ENUM ('micro','small','medium','large','mega','sovereign');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
  CREATE TYPE opportunity_sector_enum AS ENUM (
    'agriculture','industry','infrastructure','real_estate',
    'tourism','financial','technology','energy','healthcare','education','other'
  );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

CREATE TABLE IF NOT EXISTS opportunities (
    id               TEXT                    PRIMARY KEY,
    title            TEXT                    NOT NULL,
    title_ar         TEXT,
    sector           opportunity_sector_enum NOT NULL,
    size             opportunity_size_enum   NOT NULL,
    summary          TEXT,
    location         TEXT,
    regulatory_note  TEXT,
    last_updated     DATE,
    created_at       TIMESTAMPTZ             NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ             NOT NULL DEFAULT now()
);

-- Join: opportunities ↔ laws
CREATE TABLE IF NOT EXISTS opportunity_law_refs (
    opportunity_id TEXT NOT NULL REFERENCES opportunities(id) ON DELETE CASCADE,
    law_id         TEXT NOT NULL REFERENCES laws(id) ON DELETE CASCADE,
    note_en        TEXT,
    PRIMARY KEY (opportunity_id, law_id)
);

CREATE INDEX IF NOT EXISTS idx_opp_sector  ON opportunities(sector);
CREATE INDEX IF NOT EXISTS idx_opp_size    ON opportunities(size);
CREATE INDEX IF NOT EXISTS idx_opp_title_trgm ON opportunities USING gin(title gin_trgm_ops);

DROP TRIGGER IF EXISTS trg_opp_updated_at ON opportunities;
CREATE TRIGGER trg_opp_updated_at
    BEFORE UPDATE ON opportunities
    FOR EACH ROW EXECUTE FUNCTION update_updated_at();

-- ── Seed from opportunities.json values ──────────────────────
INSERT INTO opportunities (id,title,title_ar,sector,size,summary,location,regulatory_note,last_updated) VALUES
  ('opp-agri-001','Greenhouse Vegetable Farming – Homs','زراعة الخضروات في البيوت المحمية – حمص','agriculture','small','Protected agriculture in Homs. Water-efficient drip irrigation. Export potential to Lebanon and Jordan.','Homs Governorate','Investment Law 18/2021 and Agricultural Development Authority licensing.','2025-11-01'),
  ('opp-industry-001','Pharmaceutical Manufacturing Plant – Aleppo','مصنع أدوية – حلب','industry','large','Generic medicines manufacturing under Law 18/2021. 10-year tax exemption. Sheikh Najjar Free Zone.','Aleppo – Sheikh Najjar Industrial City','Free zone rules under Decree 36/2022. MOH registration required.','2025-09-15'),
  ('opp-infra-001','Latakia Port Container Terminal Expansion','توسعة محطة الحاويات في ميناء اللاذقية','infrastructure','mega','PPP container terminal expansion. Sovereign-backed concession model.','Latakia','PPP framework Law 5/2016. Council of Ministers approval required.','2025-12-01'),
  ('opp-re-001','Affordable Housing Development – Damascus Suburbs','إسكان ميسور التكلفة – ريف دمشق','real_estate','large','Residential reconstruction under HUDC. Linked to HLP Law 10/2018 regularisation zones.','Rural Damascus','Law 10/2018 applies. Legal due diligence on title essential.','2025-10-20'),
  ('opp-agri-002','Olive Oil Processing Cooperative – Tartus','تعاونية معاصر زيت الزيتون – طرطوس','agriculture','medium','Olive oil cold-press and export cooperative. High EU export potential.','Tartus / Coastal Region','Cooperatives Law 16/2008. Export licensing via GEZA.','2025-08-01'),
  ('opp-tourism-001','Eco-Tourism Resort – Krak des Chevaliers','منتجع سياحي بيئي – قلعة الحصن','tourism','medium','Boutique eco-lodge near UNESCO World Heritage site.','Homs Governorate','Heritage site buffer zone restrictions apply.','2025-07-15'),
  ('opp-financial-001','Microfinance Institution – SME Lending','مؤسسة تمويل متناهي الصغر للمنشآت الصغيرة','financial','small','Licensed MFI targeting SME reconstruction loans.','Damascus','Central Bank licensing. Microfinance Decree 15/2007 applies.','2025-06-01')
ON CONFLICT (id) DO UPDATE SET
    title_ar        = EXCLUDED.title_ar,
    summary         = EXCLUDED.summary,
    regulatory_note = EXCLUDED.regulatory_note,
    updated_at      = now();

-- Law refs for each opportunity
INSERT INTO opportunity_law_refs (opportunity_id, law_id) VALUES
  ('opp-agri-001',    'LAW-18-2021'),
  ('opp-industry-001','LAW-18-2021'),
  ('opp-industry-001','DECREE-36-2022'),
  ('opp-infra-001',   'LAW-5-2016'),
  ('opp-re-001',      'LAW-10-2018'),
  ('opp-agri-002',    'LAW-16-2008'),
  ('opp-financial-001','DECREE-15-2007')
ON CONFLICT DO NOTHING;
