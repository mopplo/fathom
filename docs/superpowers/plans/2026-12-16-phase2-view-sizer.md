# Phase 2 — View, Sizer, and one PortfolioRisk

**Goal:** Strategies emit beliefs. One sizer turns those beliefs into notionals for both scan notifications and execution. Order checks live in one gate, including an event-level exposure cap.

**Architecture:** `PredEdgeStrategy.on_tick` reads `features["pred_forecasts"]` and returns `probability` views. `size_probability` subtracts half the spread and the fee from the edge, then calls the existing Kelly helper. `size_target_weight` scales sleeve notional by `min(1, vol_target/vol)` when volatility is present. `fathom.portfolio.risk.check` is the pre-trade gate; `fathom.exec.risk_gate.check` re-exports it.

**Constraints:** No schema change. `evaluate_risk` stays for the Kelly and account-level caps. `SizerConfig.kelly_fraction` defaults to 0.1; scan and pred_edge pass `Settings.kelly_fraction` so an explicit env value still wins. `collect_pred_edge_signals` keeps its SQL in the shell so the existing fake connection tests still run.
