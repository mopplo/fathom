-- Older settlement code closed these paper positions without a fill row.
INSERT INTO exec_fills (
  order_id, price, qty, fee_usd, slippage_usd, mode, venue_fill_id,
  realized_pnl_usd, source, strategy, lane, symbol_or_market, side
)
SELECT
  NULL, 1.0, 29.4117647058824, 0, 0, 'paper',
  'settle:pred_edge_paper:0x01331861bc31f7fe7fd3a6915b2f3a3b73000000000000000000000000000000',
  19.4067647058824, 'settlement', 'pred_edge_paper', 'PRED',
  '0x01331861bc31f7fe7fd3a6915b2f3a3b73000000000000000000000000000000', 'sell'
WHERE NOT EXISTS (
  SELECT 1 FROM exec_fills
  WHERE venue_fill_id = 'settle:pred_edge_paper:0x01331861bc31f7fe7fd3a6915b2f3a3b73000000000000000000000000000000'
);

INSERT INTO exec_fills (
  order_id, price, qty, fee_usd, slippage_usd, mode, venue_fill_id,
  realized_pnl_usd, source, strategy, lane, symbol_or_market, side
)
SELECT
  NULL, 1.0, 13.4318334452653, 0, 0, 'paper',
  'settle:pred_edge_paper:0x02f498b4d51a865bd33f79cb5bc6ba8528000900000000000000000000000000',
  3.42683344526528, 'settlement', 'pred_edge_paper', 'PRED',
  '0x02f498b4d51a865bd33f79cb5bc6ba8528000900000000000000000000000000', 'sell'
WHERE NOT EXISTS (
  SELECT 1 FROM exec_fills
  WHERE venue_fill_id = 'settle:pred_edge_paper:0x02f498b4d51a865bd33f79cb5bc6ba8528000900000000000000000000000000'
);
