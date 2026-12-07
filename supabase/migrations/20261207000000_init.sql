-- Fathom v0 schema

CREATE TABLE IF NOT EXISTS markets (
  id BIGSERIAL PRIMARY KEY,
  venue TEXT NOT NULL,
  market_id TEXT NOT NULL,
  slug TEXT,
  question TEXT NOT NULL,
  category TEXT,
  end_time TIMESTAMPTZ,
  raw JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (venue, market_id)
);

CREATE TABLE IF NOT EXISTS market_snapshots (
  id BIGSERIAL PRIMARY KEY,
  venue TEXT NOT NULL,
  market_id TEXT NOT NULL,
  yes_price DOUBLE PRECISION,
  no_price DOUBLE PRECISION,
  mid_price DOUBLE PRECISION,
  volume_24h DOUBLE PRECISION,
  liquidity DOUBLE PRECISION,
  spread DOUBLE PRECISION,
  captured_at TIMESTAMPTZ NOT NULL,
  raw JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_snapshots_market_time
  ON market_snapshots (venue, market_id, captured_at DESC);

CREATE TABLE IF NOT EXISTS candidates (
  id BIGSERIAL PRIMARY KEY,
  venue TEXT NOT NULL,
  market_id TEXT NOT NULL,
  question TEXT NOT NULL,
  yes_price DOUBLE PRECISION NOT NULL,
  liquidity DOUBLE PRECISION,
  volume_24h DOUBLE PRECISION,
  spread DOUBLE PRECISION,
  hours_to_end DOUBLE PRECISION,
  category TEXT,
  passed_rules JSONB NOT NULL DEFAULT '[]'::jsonb,
  snapshot_id BIGINT REFERENCES market_snapshots(id),
  strategy TEXT NOT NULL,
  strategy_version TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_candidates_created ON candidates (created_at DESC);

CREATE TABLE IF NOT EXISTS forecasts (
  id BIGSERIAL PRIMARY KEY,
  candidate_id BIGINT REFERENCES candidates(id),
  venue TEXT NOT NULL,
  market_id TEXT NOT NULL,
  p DOUBLE PRECISION NOT NULL,
  m DOUBLE PRECISION NOT NULL,
  rationale TEXT NOT NULL,
  counterargument TEXT NOT NULL,
  confidence DOUBLE PRECISION NOT NULL,
  model TEXT NOT NULL,
  prompt_version TEXT NOT NULL,
  tokens_in INTEGER NOT NULL DEFAULT 0,
  tokens_out INTEGER NOT NULL DEFAULT 0,
  cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0,
  snapshot_id BIGINT REFERENCES market_snapshots(id),
  strategy TEXT NOT NULL,
  strategy_version TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_forecasts_market ON forecasts (venue, market_id);

CREATE TABLE IF NOT EXISTS decisions (
  id BIGSERIAL PRIMARY KEY,
  forecast_id BIGINT REFERENCES forecasts(id),
  venue TEXT NOT NULL,
  market_id TEXT NOT NULL,
  action TEXT NOT NULL DEFAULT 'proposed',
  suggested_size_usd DOUBLE PRECISION NOT NULL DEFAULT 0,
  risk_allow BOOLEAN NOT NULL DEFAULT FALSE,
  risk_reason TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT 'system',
  strategy TEXT NOT NULL,
  strategy_version TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS trades (
  id BIGSERIAL PRIMARY KEY,
  decision_id BIGINT REFERENCES decisions(id),
  forecast_id BIGINT REFERENCES forecasts(id),
  venue TEXT NOT NULL,
  market_id TEXT NOT NULL,
  side TEXT NOT NULL DEFAULT 'yes',
  price DOUBLE PRECISION NOT NULL,
  qty DOUBLE PRECISION NOT NULL,
  notional_usd DOUBLE PRECISION NOT NULL,
  fee_usd DOUBLE PRECISION NOT NULL DEFAULT 0,
  settled BOOLEAN NOT NULL DEFAULT FALSE,
  strategy TEXT NOT NULL,
  strategy_version TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS outcomes (
  id BIGSERIAL PRIMARY KEY,
  forecast_id BIGINT NOT NULL UNIQUE REFERENCES forecasts(id),
  venue TEXT NOT NULL,
  market_id TEXT NOT NULL,
  outcome TEXT NOT NULL,
  pnl_usd DOUBLE PRECISION,
  brier_ai DOUBLE PRECISION NOT NULL,
  brier_market DOUBLE PRECISION NOT NULL,
  strategy TEXT NOT NULL,
  strategy_version TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS paper_positions (
  id BIGSERIAL PRIMARY KEY,
  symbol TEXT NOT NULL,
  side TEXT NOT NULL,
  qty DOUBLE PRECISION NOT NULL,
  avg_price DOUBLE PRECISION NOT NULL,
  strategy TEXT NOT NULL,
  strategy_version TEXT NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (symbol, strategy)
);

CREATE TABLE IF NOT EXISTS paper_fills (
  id BIGSERIAL PRIMARY KEY,
  symbol TEXT NOT NULL,
  side TEXT NOT NULL,
  qty DOUBLE PRECISION NOT NULL,
  price DOUBLE PRECISION NOT NULL,
  fee_usd DOUBLE PRECISION NOT NULL DEFAULT 0,
  slippage_usd DOUBLE PRECISION NOT NULL DEFAULT 0,
  strategy TEXT NOT NULL,
  strategy_version TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS llm_usage (
  usage_date DATE PRIMARY KEY,
  cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0,
  calls INTEGER NOT NULL DEFAULT 0,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS job_runs (
  id BIGSERIAL PRIMARY KEY,
  job_name TEXT NOT NULL,
  status TEXT NOT NULL,
  started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  finished_at TIMESTAMPTZ,
  detail JSONB NOT NULL DEFAULT '{}'::jsonb,
  error TEXT
);

CREATE INDEX IF NOT EXISTS idx_job_runs_name_started ON job_runs (job_name, started_at DESC);
