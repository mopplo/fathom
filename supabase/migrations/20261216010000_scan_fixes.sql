-- Scan / settle fixes: snapshot indexes, trade settlement columns, stale jobs

CREATE INDEX IF NOT EXISTS idx_candidates_snapshot ON candidates (snapshot_id);
CREATE INDEX IF NOT EXISTS idx_forecasts_snapshot ON forecasts (snapshot_id);
CREATE INDEX IF NOT EXISTS idx_forecasts_market_created
  ON forecasts (venue, market_id, created_at DESC);

ALTER TABLE trades ADD COLUMN IF NOT EXISTS pnl_usd DOUBLE PRECISION;
ALTER TABLE trades ADD COLUMN IF NOT EXISTS settled_at TIMESTAMPTZ;

UPDATE job_runs
SET status = 'error',
    error = 'stale: never finished',
    finished_at = NOW()
WHERE status = 'running'
  AND started_at < NOW() - INTERVAL '1 day';
