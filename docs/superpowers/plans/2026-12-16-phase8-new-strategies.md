# Phase 8 — Three paper strategies

**Goal:** Add structural basket arb, daily time-series momentum, and funding-carry alerts. None of them are on the default cron list.

**Architecture:**
- `pred_struct_arb` buys every YES in a neg-risk event when the asks sum to less than `1 - cost`. It does not call an LLM.
- `crypto_tsmom_daily` is long-only daily momentum. The shared sizer scales the sleeve by `vol_target / vol`. `cex_ma` stays registered as the infrastructure check.
- `crypto_funding_carry` emits an alert (`record_only`) for a spot-long plus perp-short when funding is above the threshold. The runner counts it and does not send a perp order.

Enable one with `fathom-exec --mode paper --strategies crypto_tsmom_daily`. Run `fathom-backtest` before considering live, and only after a report meets the promotion block in `config/strategies.toml`.
