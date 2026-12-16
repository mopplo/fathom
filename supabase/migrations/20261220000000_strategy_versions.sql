-- Record the parameter-hash version on orders. Forecasts already have strategy_version.
-- Apply manually in Supabase. Inserts omit the column until it exists.

ALTER TABLE exec_orders ADD COLUMN IF NOT EXISTS strategy_version TEXT NOT NULL DEFAULT '';
