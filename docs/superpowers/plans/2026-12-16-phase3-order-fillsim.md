# Phase 3 — Order delta and book fills

**Goal:** Orders are the gap between a target quantity and the open quantity, and paper fills walk the order book when one is attached.

**Architecture:** `order_from_target` emits a buy or sell for the quantity gap. `submit_intent` owns the pending → venue → filled/partial/rejected commits. `simulate_fill` walks asks for buys and bids for sells; with no book it keeps the fixed slippage model and marks `fill_model=fixed`. `PaperAdapter` reads `intent.meta["book"]`.

**Migration:** `supabase/migrations/20261217000000_order_state.sql` adds `quote_snapshot`, `fill_model`, `submitted_at`, `filled_qty`, and allows status `partial`. Apply it manually in Supabase. Before it runs, a partial fill is stored as `submitted` and the snapshot stays on the in-memory result only.
