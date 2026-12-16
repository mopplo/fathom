# P5 history and backtest

`ReplayMarketData` only returns quotes and closed bars at or before `now`. `run_backtest` reuses the sizer, risk check, fill simulator, and `derive_positions`. `fathom-backtest` reads `kline_history`, writes `backtest_runs`, and exits 2 when history is empty.

Migration: `supabase/migrations/20261219000000_history.sql` (`quote_history`, `kline_history`, `backtest_runs`). Apply it in Supabase before running the CLI. `prune_snapshots` does not delete those history tables.
