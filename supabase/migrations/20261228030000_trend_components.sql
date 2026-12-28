-- Quantity held by each lookback of the equal-weight trend ensemble.
ALTER TABLE exec_positions ADD COLUMN IF NOT EXISTS trend_components JSONB;
-- Daily open prices allow backtests to fill after the signal candle closes.
ALTER TABLE kline_history ADD COLUMN IF NOT EXISTS open DOUBLE PRECISION;
