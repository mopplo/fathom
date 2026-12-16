# Phase 1 — Pure Strategy and Market Data View

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Strategies become pure functions of a clock and a market-data view, and `cex_ma` only trades on closed candles.

**Architecture:** New `fathom.strategy` package holds `Clock`, `MarketDataView`, `StrategyContext`, `View`, and the `Strategy` protocol. `CexMaStrategy.on_tick` reads closes through the view and returns weight views. `collect_cex_ma_signals` stays as a compatibility shell that builds the context and turns views into the existing `Signal` objects.

**Tech Stack:** Python 3.12, dataclasses, pytest. No new dependencies.

## Global Constraints

- Branch: `dev`. Commit author and committer: `mopplo <mopplolabs@gmail.com>`. Do not change git config.
- No new Python dependencies.
- `uv run pytest` and `uv run ruff check src tests` stay green.
- `fathom-exec --strategies cex_ma` keeps emitting `Signal` with `strategy="cex_ma_paper"`.
- Forming candles (close time after `now`) are never visible to a strategy.

---

### Task 1: Clock, View, context, protocol

**Files:**
- Create: `src/fathom/strategy/clock.py`
- Create: `src/fathom/strategy/view.py`
- Create: `src/fathom/strategy/context.py`
- Create: `src/fathom/strategy/base.py`
- Create: `src/fathom/strategy/__init__.py`
- Test: `tests/test_strategy_clock.py`

- [ ] `SystemClock.now()` is timezone-aware UTC. `FixedClock` returns the instant it was given.
- [ ] `View` fields: `instrument`, `kind` (`probability` | `target_weight` | `alert`), `value`, `confidence`, `event_key`, `meta`.
- [ ] `StrategyContext` is frozen: `now`, `data`, `positions`, `features`.
- [ ] `Strategy` protocol: `name`, `version`, `lane`, `cadence`, `on_tick(ctx) -> list[View]`.

### Task 2: MarketDataView

**Files:**
- Create: `src/fathom/strategy/marketdata.py`
- Test: `tests/test_marketdata.py`

- [ ] `Bar` has `open_time`, `close_time`, `close`.
- [ ] `MemoryMarketData.closes` returns only bars with `close_time <= now`, newest last, capped by `limit`.
- [ ] `LiveMarketData.closes` reads Binance kline rows (index 4 = close, index 6 = close time ms) from `CexSpotAdapter` and drops the forming bar.
- [ ] `quote` and `book` delegate to the wrapped adapters. Missing book returns `None`.

### Task 3: CexMaStrategy

**Files:**
- Modify: `src/fathom/exec/strategies/cex_ma.py`
- Test: `tests/test_strategy_cex_ma.py`

- [ ] `CexMaStrategy.on_tick` does not construct an adapter.
- [ ] Golden cross on closed bars emits `target_weight` 1.0. Death cross emits 0.0. No cross emits nothing.
- [ ] A cross that exists only on a still-open bar emits nothing.
- [ ] `collect_cex_ma_signals` builds `LiveMarketData` + `StrategyContext`, calls `on_tick`, and maps views to `Signal` using the existing position check, notional, and signal key shape `cex_ma:{symbol}:{long|flat}:{bar_count}:{price:.4f}`.
