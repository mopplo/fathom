-- Fathom exec ledger fixes: realized PnL on fills + index for stale pending

ALTER TABLE exec_fills ADD COLUMN IF NOT EXISTS realized_pnl_usd DOUBLE PRECISION;

CREATE INDEX IF NOT EXISTS idx_exec_orders_live_pending
  ON exec_orders (strategy, mode, status, created_at);
