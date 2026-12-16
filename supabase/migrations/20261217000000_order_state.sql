-- Order state for book-aware paper fills.
-- Safe to run more than once. Apply manually in Supabase.
-- Until this runs, the app keeps writing the old columns and stores a
-- partial fill as status 'submitted'.

ALTER TABLE exec_orders ADD COLUMN IF NOT EXISTS quote_snapshot JSONB;
ALTER TABLE exec_orders ADD COLUMN IF NOT EXISTS fill_model TEXT;
ALTER TABLE exec_orders ADD COLUMN IF NOT EXISTS submitted_at TIMESTAMPTZ;
ALTER TABLE exec_orders ADD COLUMN IF NOT EXISTS filled_qty DOUBLE PRECISION;

DO $$
DECLARE r record;
BEGIN
  FOR r IN
    SELECT con.conname
    FROM pg_constraint con
    JOIN pg_class rel ON rel.oid = con.conrelid
    JOIN pg_namespace nsp ON nsp.oid = rel.relnamespace
    WHERE nsp.nspname = 'public'
      AND rel.relname = 'exec_orders'
      AND con.contype = 'c'
      AND pg_get_constraintdef(con.oid) ILIKE '%status%'
  LOOP
    EXECUTE format('ALTER TABLE exec_orders DROP CONSTRAINT %I', r.conname);
  END LOOP;
END $$;

ALTER TABLE exec_orders
  ADD CONSTRAINT exec_orders_status_check
  CHECK (status IN ('pending', 'submitted', 'partial', 'filled', 'rejected', 'cancelled'));
