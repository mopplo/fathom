# History collector

`fathom-history` fills the tables that `fathom-backtest` and replay read.

- `kline_history`: every symbol in `PAPER_SYMBOLS`, intervals `1h` and `1d`, closed bars only. Instrument is the bare symbol (`BTCUSDT`), the same key `fathom-backtest --symbol` uses. A normal run pulls the latest 1000 bars; `--backfill-days N` pages forward from N days ago with Binance `startTime`.
- `quote_history`: Polymarket markets that were candidates in the last 24 hours and have not ended. One row per market per minute (`ts` floored), instrument `polymarket:<market_id>`. `book` stores up to 10 levels per side, best price first, plus `token_id`, the same `{bids, asks}` shape the fill simulator reads.

Inserts use `ON CONFLICT DO NOTHING`, so reruns and overlapping backfills are safe. Klines and quotes commit separately; a failure in one is recorded in `job_runs.detail.errors` and does not drop the other.

Schedule: `.github/workflows/history.yml` every 15 minutes. GitHub runs schedules from the default branch only. One manual run with `backfill_days` (for example 730) seeds two years of daily bars; hourly bars come back as far as Binance serves them.

Then: `fathom-backtest --strategy cex_ma --symbol BTCUSDT --interval 1d --from 2025-01-01 --to 2026-12-01`.
