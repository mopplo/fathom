-- Append-only fill source, nullable order for manual trades, and equity marks.
-- Apply manually in Supabase. The app skips equity writes until this exists.

ALTER TABLE exec_fills ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'strategy';
ALTER TABLE exec_fills ADD COLUMN IF NOT EXISTS strategy TEXT;
ALTER TABLE exec_fills ADD COLUMN IF NOT EXISTS lane TEXT;
ALTER TABLE exec_fills ADD COLUMN IF NOT EXISTS symbol_or_market TEXT;
ALTER TABLE exec_fills ADD COLUMN IF NOT EXISTS side TEXT;

ALTER TABLE exec_fills ALTER COLUMN order_id DROP NOT NULL;

CREATE TABLE IF NOT EXISTS equity_snapshots (
  id BIGSERIAL PRIMARY KEY,
  strategy TEXT NOT NULL,
  mode TEXT NOT NULL,
  ts TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  cash DOUBLE PRECISION NOT NULL DEFAULT 0,
  mtm_value DOUBLE PRECISION NOT NULL DEFAULT 0,
  realized DOUBLE PRECISION NOT NULL DEFAULT 0,
  unrealized DOUBLE PRECISION NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_equity_snapshots_strategy_ts
  ON equity_snapshots (strategy, mode, ts DESC);
