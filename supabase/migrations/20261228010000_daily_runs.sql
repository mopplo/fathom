-- One persisted run per daily strategy, mode and UTC day.
CREATE TABLE IF NOT EXISTS exec_daily_runs (
  strategy TEXT NOT NULL,
  mode TEXT NOT NULL CHECK (mode IN ('paper', 'live')),
  day DATE NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('running', 'ok', 'retry')),
  attempts INTEGER NOT NULL DEFAULT 1,
  started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  finished_at TIMESTAMPTZ,
  detail JSONB NOT NULL DEFAULT '{}'::jsonb,
  PRIMARY KEY (strategy, mode, day)
);
ALTER TABLE exec_daily_runs ENABLE ROW LEVEL SECURITY;
GRANT ALL ON exec_daily_runs TO service_role;
GRANT SELECT ON exec_daily_runs TO anon, authenticated;
CREATE POLICY exec_daily_runs_read ON exec_daily_runs FOR SELECT TO anon, authenticated USING (true);
