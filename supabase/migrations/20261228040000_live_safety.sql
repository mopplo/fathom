-- Unknown live orders remain blocked until the exchange confirms their outcome.
ALTER TABLE exec_orders DROP CONSTRAINT IF EXISTS exec_orders_status_check;
ALTER TABLE exec_orders
  ADD CONSTRAINT exec_orders_status_check
  CHECK (status IN (
    'pending', 'submitted', 'unknown', 'partial', 'filled', 'rejected', 'cancelled'
  ));

ALTER TABLE exec_orders ADD COLUMN IF NOT EXISTS venue_detail JSONB;

-- Account balances when live reconciliation first starts.
CREATE TABLE IF NOT EXISTS exec_live_baseline (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  balances JSONB NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
ALTER TABLE exec_live_baseline ENABLE ROW LEVEL SECURITY;
GRANT ALL ON exec_live_baseline TO service_role;

-- Backend evaluation shared with the dashboard.
CREATE TABLE IF NOT EXISTS exec_live_gates (
  strategy TEXT PRIMARY KEY,
  result JSONB NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
ALTER TABLE exec_live_gates ENABLE ROW LEVEL SECURITY;
GRANT ALL ON exec_live_gates TO service_role;
GRANT SELECT ON exec_live_gates TO anon, authenticated;
DROP POLICY IF EXISTS exec_live_gates_read ON exec_live_gates;
CREATE POLICY exec_live_gates_read ON exec_live_gates FOR SELECT TO anon, authenticated USING (true);
