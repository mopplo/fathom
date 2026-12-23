-- Forward-return evaluation columns and dedup index on chain_signals.
-- App degrades via SAVEPOINT until this migration is applied.

ALTER TABLE chain_signals ADD COLUMN IF NOT EXISTS entry_price_usd DOUBLE PRECISION;
ALTER TABLE chain_signals ADD COLUMN IF NOT EXISTS ret_1h DOUBLE PRECISION;
ALTER TABLE chain_signals ADD COLUMN IF NOT EXISTS ret_4h DOUBLE PRECISION;
ALTER TABLE chain_signals ADD COLUMN IF NOT EXISTS ret_24h DOUBLE PRECISION;
ALTER TABLE chain_signals ADD COLUMN IF NOT EXISTS evaluated_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_chain_signals_dedup
  ON chain_signals (chain_id, pair_address, kind, created_at DESC);
