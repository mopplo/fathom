# Phase 6 — Strategy config and promotion

**Goal:** Strategy parameters live in `config/strategies.toml`, and live mode turns on only when the latest stored evaluation meets that file's promotion block.

**Architecture:** `params_version` is the first 12 hex chars of the sha256 of canonical JSON params. Orders store it in `exec_orders.strategy_version` when the column exists, and always copy it into `signal_json`. Scan writes the same style of version on forecasts. `check_live_gate` reads `backtest_runs.report` instead of counting fills itself.

**Migration:** `supabase/migrations/20261220000000_strategy_versions.sql`. Apply manually in Supabase.
