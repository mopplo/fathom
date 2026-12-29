-- Raise the trend sleeve so orders clear Binance minimums, and keep the extra
-- capital out of reported profit.
UPDATE exec_controls
SET bankroll_usd = 200.0,
    max_order_usd = 100.0,
    paper_max_order_usd = 100.0,
    daily_loss_limit_usd = 20.0,
    updated_at = NOW()
WHERE strategy = 'crypto_tsmom_daily';

UPDATE equity_snapshots
SET cash = cash + 100.0
WHERE strategy = 'crypto_tsmom_daily'
  AND mode = 'paper';
