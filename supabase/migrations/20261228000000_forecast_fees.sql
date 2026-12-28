-- Record the Polymarket taker fee rate at forecast time.
ALTER TABLE forecasts ADD COLUMN IF NOT EXISTS fee_rate DOUBLE PRECISION;

WITH data AS (
  SELECT f.id,
         CASE
           WHEN s.raw -> 'feesEnabled' IS NOT NULL THEN s.raw
           ELSE m.raw
         END AS raw
  FROM forecasts f
  LEFT JOIN market_snapshots s ON s.id = f.snapshot_id
  LEFT JOIN markets m ON m.venue = f.venue AND m.market_id = f.market_id
)
UPDATE forecasts f
SET fee_rate = CASE
  WHEN d.raw ->> 'feesEnabled' = 'false' THEN 0
  WHEN jsonb_typeof(d.raw -> 'feeSchedule' -> 'rate') = 'number'
       AND COALESCE((d.raw -> 'feeSchedule' ->> 'exponent')::numeric, 1) = 1
    THEN (d.raw -> 'feeSchedule' ->> 'rate')::double precision
  ELSE NULL
END
FROM data d
WHERE d.id = f.id AND f.fee_rate IS NULL;
