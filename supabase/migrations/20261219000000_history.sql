-- Long-lived quotes and klines. prune_snapshots only deletes market_snapshots.
-- Apply manually in Supabase. Backtests no-op until these tables exist.

CREATE TABLE IF NOT EXISTS quote_history (
  instrument TEXT NOT NULL,
  ts TIMESTAMPTZ NOT NULL,
  bid DOUBLE PRECISION,
  ask DOUBLE PRECISION,
  mid DOUBLE PRECISION,
  book JSONB,
  PRIMARY KEY (instrument, ts)
);

CREATE TABLE IF NOT EXISTS kline_history (
  instrument TEXT NOT NULL,
  interval TEXT NOT NULL,
  open_time TIMESTAMPTZ NOT NULL,
  close_time TIMESTAMPTZ NOT NULL,
  close DOUBLE PRECISION NOT NULL,
  PRIMARY KEY (instrument, interval, open_time)
);

CREATE TABLE IF NOT EXISTS backtest_runs (
  id BIGSERIAL PRIMARY KEY,
  strategy TEXT NOT NULL,
  strategy_version TEXT NOT NULL DEFAULT '',
  started_at TIMESTAMPTZ,
  finished_at TIMESTAMPTZ,
  params JSONB NOT NULL DEFAULT '{}'::jsonb,
  report JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
