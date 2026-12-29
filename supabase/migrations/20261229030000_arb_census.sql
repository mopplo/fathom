-- Read-only neg-risk basket census. No orders are written from this job.
CREATE TABLE IF NOT EXISTS arb_census_scans (
  id BIGSERIAL PRIMARY KEY,
  scanned_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  events INTEGER NOT NULL DEFAULT 0,
  opportunities INTEGER NOT NULL DEFAULT 0,
  detail JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE IF NOT EXISTS arb_census_baskets (
  id BIGSERIAL PRIMARY KEY,
  scan_id BIGINT NOT NULL REFERENCES arb_census_scans(id),
  event_key TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('yes_basket', 'no_basket')),
  shares DOUBLE PRECISION NOT NULL,
  cost DOUBLE PRECISION NOT NULL,
  fees DOUBLE PRECISION NOT NULL,
  profit DOUBLE PRECISION NOT NULL,
  fillable_usd DOUBLE PRECISION NOT NULL,
  opportunity BOOLEAN NOT NULL DEFAULT FALSE,
  legs JSONB NOT NULL DEFAULT '[]'::jsonb
);

CREATE INDEX IF NOT EXISTS idx_arb_census_baskets_scan
  ON arb_census_baskets (scan_id, opportunity);

ALTER TABLE arb_census_scans ENABLE ROW LEVEL SECURITY;
ALTER TABLE arb_census_baskets ENABLE ROW LEVEL SECURITY;
GRANT ALL ON arb_census_scans TO service_role;
GRANT ALL ON arb_census_baskets TO service_role;
GRANT SELECT ON arb_census_scans TO anon, authenticated;
GRANT SELECT ON arb_census_baskets TO anon, authenticated;
CREATE POLICY arb_census_scans_read ON arb_census_scans
  FOR SELECT TO anon, authenticated USING (true);
CREATE POLICY arb_census_baskets_read ON arb_census_baskets
  FOR SELECT TO anon, authenticated USING (true);
