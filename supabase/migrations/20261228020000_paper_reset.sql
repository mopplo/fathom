-- Separate paper order limits from live limits and preserve old fills as marked history.
ALTER TABLE exec_controls ADD COLUMN IF NOT EXISTS paper_max_order_usd DOUBLE PRECISION;
ALTER TABLE exec_orders ADD COLUMN IF NOT EXISTS data_flag TEXT NOT NULL DEFAULT '';

UPDATE exec_controls
SET paper_max_order_usd = 50.0,
    max_order_usd = LEAST(max_order_usd, 10.0),
    updated_at = NOW()
WHERE strategy = 'crypto_tsmom_daily';

UPDATE exec_controls
SET paper_max_order_usd = max_order_usd
WHERE paper_max_order_usd IS NULL;

UPDATE exec_orders o
SET data_flag = 'legacy_price'
WHERE o.mode = 'paper'
  AND o.data_flag = ''
  AND EXISTS (SELECT 1 FROM exec_fills f WHERE f.order_id = o.id)
  AND COALESCE(o.signal_json ->> 'execution_model', '') <> 'current_book_v1';

CREATE TABLE IF NOT EXISTS exec_paper_epochs (
  strategy TEXT PRIMARY KEY,
  started_at TIMESTAMPTZ,
  baseline_realized_usd DOUBLE PRECISION NOT NULL DEFAULT 0,
  requested_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
ALTER TABLE exec_paper_epochs ENABLE ROW LEVEL SECURITY;
GRANT ALL ON exec_paper_epochs TO service_role;
GRANT SELECT ON exec_paper_epochs TO anon, authenticated;
CREATE POLICY exec_paper_epochs_read ON exec_paper_epochs FOR SELECT TO anon, authenticated USING (true);

INSERT INTO exec_paper_epochs (strategy) VALUES ('crypto_tsmom_daily')
ON CONFLICT (strategy) DO NOTHING;
