-- Fathom v0.4 CHAIN lane (DexScreener)

CREATE TABLE IF NOT EXISTS chain_pairs (
  chain_id TEXT NOT NULL,
  pair_address TEXT NOT NULL,
  base_symbol TEXT NOT NULL DEFAULT '',
  quote_symbol TEXT NOT NULL DEFAULT '',
  dex_id TEXT NOT NULL DEFAULT '',
  url TEXT NOT NULL DEFAULT '',
  price_usd DOUBLE PRECISION,
  liquidity_usd DOUBLE PRECISION,
  volume_h1 DOUBLE PRECISION,
  volume_h24 DOUBLE PRECISION,
  price_change_m5 DOUBLE PRECISION,
  price_change_h1 DOUBLE PRECISION,
  price_change_h24 DOUBLE PRECISION,
  txns_h1_buys INTEGER,
  txns_h1_sells INTEGER,
  fdv DOUBLE PRECISION,
  pair_created_at TIMESTAMPTZ,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  PRIMARY KEY (chain_id, pair_address)
);

CREATE INDEX IF NOT EXISTS idx_chain_pairs_updated ON chain_pairs (updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_chain_pairs_volume ON chain_pairs (volume_h24 DESC NULLS LAST);

CREATE TABLE IF NOT EXISTS chain_signals (
  id BIGSERIAL PRIMARY KEY,
  pair_address TEXT NOT NULL,
  chain_id TEXT NOT NULL,
  kind TEXT NOT NULL
    CHECK (kind IN ('volume_spike', 'price_move', 'new_pool', 'buy_pressure')),
  score DOUBLE PRECISION NOT NULL DEFAULT 0,
  reason TEXT NOT NULL DEFAULT '',
  snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_chain_signals_created ON chain_signals (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_chain_signals_pair ON chain_signals (chain_id, pair_address, created_at DESC);

GRANT ALL ON ALL TABLES IN SCHEMA public TO service_role;
GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO service_role;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO anon, authenticated;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO anon, authenticated;
