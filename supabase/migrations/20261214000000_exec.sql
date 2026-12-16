-- Fathom v0.3 execution ledger

CREATE TABLE IF NOT EXISTS exec_controls (
  strategy TEXT PRIMARY KEY,
  lane TEXT NOT NULL,
  mode TEXT NOT NULL DEFAULT 'paper'
    CHECK (mode IN ('off', 'paper', 'live')),
  halted BOOLEAN NOT NULL DEFAULT FALSE,
  halt_reason TEXT NOT NULL DEFAULT '',
  daily_loss_limit_usd DOUBLE PRECISION NOT NULL DEFAULT 5.0,
  max_order_usd DOUBLE PRECISION NOT NULL DEFAULT 10.0,
  max_open_positions INTEGER NOT NULL DEFAULT 3,
  bankroll_usd DOUBLE PRECISION NOT NULL DEFAULT 100.0,
  symbol_whitelist TEXT NOT NULL DEFAULT 'BTCUSDT,ETHUSDT',
  cooldown_seconds INTEGER NOT NULL DEFAULT 300,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS exec_orders (
  id BIGSERIAL PRIMARY KEY,
  client_order_id TEXT NOT NULL UNIQUE,
  strategy TEXT NOT NULL,
  lane TEXT NOT NULL,
  venue TEXT NOT NULL,
  symbol_or_market TEXT NOT NULL,
  side TEXT NOT NULL,
  qty DOUBLE PRECISION NOT NULL,
  limit_price DOUBLE PRECISION,
  notional_usd DOUBLE PRECISION NOT NULL DEFAULT 0,
  mode TEXT NOT NULL CHECK (mode IN ('paper', 'live')),
  status TEXT NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending', 'submitted', 'filled', 'rejected', 'cancelled')),
  reject_reason TEXT NOT NULL DEFAULT '',
  signal_json JSONB NOT NULL DEFAULT '{}'::jsonb,
  venue_order_id TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_exec_orders_strategy_created
  ON exec_orders (strategy, created_at DESC);

CREATE TABLE IF NOT EXISTS exec_fills (
  id BIGSERIAL PRIMARY KEY,
  order_id BIGINT NOT NULL REFERENCES exec_orders(id),
  price DOUBLE PRECISION NOT NULL,
  qty DOUBLE PRECISION NOT NULL,
  fee_usd DOUBLE PRECISION NOT NULL DEFAULT 0,
  slippage_usd DOUBLE PRECISION NOT NULL DEFAULT 0,
  mode TEXT NOT NULL CHECK (mode IN ('paper', 'live')),
  venue_fill_id TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_exec_fills_order ON exec_fills (order_id);
CREATE INDEX IF NOT EXISTS idx_exec_fills_created ON exec_fills (created_at DESC);

CREATE TABLE IF NOT EXISTS exec_positions (
  id BIGSERIAL PRIMARY KEY,
  strategy TEXT NOT NULL,
  lane TEXT NOT NULL,
  symbol_or_market TEXT NOT NULL,
  mode TEXT NOT NULL CHECK (mode IN ('paper', 'live')),
  side TEXT NOT NULL DEFAULT 'flat',
  qty DOUBLE PRECISION NOT NULL DEFAULT 0,
  avg_price DOUBLE PRECISION NOT NULL DEFAULT 0,
  realized_pnl_usd DOUBLE PRECISION NOT NULL DEFAULT 0,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (strategy, symbol_or_market, mode)
);

CREATE INDEX IF NOT EXISTS idx_exec_positions_lane ON exec_positions (lane, strategy);

-- Seed default controls
INSERT INTO exec_controls (strategy, lane, mode, bankroll_usd, max_order_usd, daily_loss_limit_usd)
VALUES
  -- paper max_order matches PAPER_NOTIONAL_USD; live runner should lower via CLI/SQL before going live
  ('cex_ma_paper', 'CRYPTO', 'paper', 100.0, 50.0, 5.0),
  ('pred_edge_paper', 'PRED', 'paper', 500.0, 25.0, 25.0)
ON CONFLICT (strategy) DO NOTHING;

-- Backfill paper positions → exec_positions (paper mode)
INSERT INTO exec_positions (strategy, lane, symbol_or_market, mode, side, qty, avg_price, realized_pnl_usd, updated_at)
SELECT
  p.strategy,
  'CRYPTO',
  p.symbol,
  'paper',
  p.side,
  p.qty,
  p.avg_price,
  0,
  p.updated_at
FROM paper_positions p
ON CONFLICT (strategy, symbol_or_market, mode) DO NOTHING;

-- Backfill paper fills as synthetic filled orders + fills
INSERT INTO exec_orders (
  client_order_id, strategy, lane, venue, symbol_or_market, side, qty, limit_price,
  notional_usd, mode, status, signal_json, created_at, updated_at
)
SELECT
  'backfill-paper-fill-' || f.id::text,
  f.strategy,
  'CRYPTO',
  'cex_spot',
  f.symbol,
  f.side,
  f.qty,
  f.price,
  f.price * f.qty,
  'paper',
  'filled',
  jsonb_build_object('source', 'paper_fills_backfill', 'paper_fill_id', f.id),
  f.created_at,
  f.created_at
FROM paper_fills f
ON CONFLICT (client_order_id) DO NOTHING;

INSERT INTO exec_fills (order_id, price, qty, fee_usd, slippage_usd, mode, venue_fill_id, created_at)
SELECT
  o.id,
  f.price,
  f.qty,
  f.fee_usd,
  f.slippage_usd,
  'paper',
  'paper_fill:' || f.id::text,
  f.created_at
FROM paper_fills f
JOIN exec_orders o ON o.client_order_id = 'backfill-paper-fill-' || f.id::text
WHERE NOT EXISTS (
  SELECT 1 FROM exec_fills ef WHERE ef.venue_fill_id = 'paper_fill:' || f.id::text
);

GRANT ALL ON ALL TABLES IN SCHEMA public TO service_role;
GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO service_role;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO anon, authenticated;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO anon, authenticated;
