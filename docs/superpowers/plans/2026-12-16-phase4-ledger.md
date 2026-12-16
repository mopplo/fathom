# Phase 4 — Derived positions and equity marks

**Goal:** Positions can be rebuilt from fills, and the daily loss fuse includes floating PnL.

**Architecture:** `derive_positions` replays fills with the same weighted-average rules as the order path. `fathom-rebuild-positions` rewrites the `exec_positions` cache and copies board `trades` into `exec_fills` (`source=manual`) when the ledger migration is present. `mark_open_positions` runs at the end of `fathom-exec`, writes `equity_snapshots` when that table exists, and halts on `today realized + unrealized`. Paper-table mirroring stopped. The board `/fills` route still writes `trades`, then tries `exec_fills` and reports `pending_migration` if the columns are not there yet.

**Migration:** `supabase/migrations/20261218000000_ledger.sql`. Apply manually in Supabase.
