# Fathom v0 Design Spec

**Date:** 2026-12-07  
**Status:** Approved for implementation (plan attached by user)  
**Scope:** Free-stack validation of scanning, AI probability estimates, manual journal, and CEX paper trading

## 1. Problem

Build a small, auditable system that:

1. Scans Polymarket with deterministic rules and produces a short candidate list.
2. Uses OpenCode Go only on those candidates to estimate probability `p`.
3. Compares AI Brier score against a market-price baseline after settlement.
4. Lets a human take or skip ideas, then journal real fills manually.
5. Runs a separate BTC/ETH spot paper strategy with fees and slippage.

v0 must run entirely on free tiers (GitHub Actions, Supabase, Cloudflare Worker). It must not place live orders automatically or store exchange/wallet private keys.

## 2. Non-goals (v0)

- Unattended live trading or private-key custody
- Perpetuals, arb, on-chain execution
- External news/evidence scraping (deferred to v1 after baseline AI-vs-market results)
- Render or always-on VPS (deferred until validation passes)

## 3. Architecture

Three free services:

| Role | Service |
|------|---------|
| Compute (cron jobs) | GitHub Actions + Python (`uv`) |
| Storage | Supabase Postgres (SQL migrations via Supabase CLI) |
| Interaction | Cloudflare Worker (Hono SSR panel, fill form, Telegram webhook) |

```text
Polymarket / CEX public APIs
        → GitHub Actions Python jobs
            → rule filters → OpenCode Go triage/estimate → risk sizing
            → Supabase
            → Telegram push (take/skip)
Human ↔ Cloudflare Worker ↔ Supabase
```

### 3.1 Design principles

- **Scripts scan; AI reads few candidates.** Never LLM-scan the full market list.
- **LLM proposes; risk code decides.** Position size and allow/deny are pure functions.
- **Frozen journals.** Forecast features are snapshotted before any human decision.
- **Adapters are pluggable.** Polymarket and CEX spot share a `MarketAdapter` protocol.
- **No ORM.** Python uses psycopg + pydantic; Worker uses supabase-js; schema is pure SQL.

## 4. Components

### 4.1 Adapters (`src/fathom/adapters/`)

Protocol methods:

- `list_markets() -> list[Market]`
- `snapshot(market_id) -> MarketSnapshot`
- `orderbook(market_id) -> OrderBook | None`
- `resolution(market_id) -> Resolution | None`

Implementations:

- `polymarket.py` — Gamma markets + CLOB prices/book
- `cex_spot.py` — public klines (Binance-compatible) for BTCUSDT / ETHUSDT

### 4.2 Scan filters (`src/fathom/scan/`)

Config-driven thresholds (env/settings):

- Min liquidity / volume
- Max spread
- Price band (e.g. exclude < 0.15 for cheap illiquid tickets)
- Hours-to-resolution window
- Category blacklist (e.g. chaotic macro labels when configured)

Output: `Candidate` rows with which rules they passed.

### 4.3 Research (`src/fathom/research/`)

1. **Budget breaker** — stop when daily `llm_usage` exceeds hard USD cap.
2. **Decision triage** — cheap OpenCode Go decision endpoint: worth estimating?
3. **Structured estimate** — chat completion returning JSON: `p`, `rationale`, `counterargument`, `confidence`; pydantic-validated; invalid output discarded.
4. Requests use custom User-Agent and `x-opencode-session`.
5. Cap deep estimates per scan run (default 5).

### 4.4 Risk (`src/fathom/risk/`)

Pure functions:

- Fractional Kelly with fraction `f` (default 0.25)
- Per-trade max loss 1–2% of bankroll
- Total exposure and unresolved exposure caps
- Returns `RiskDecision(allow, size, reason)`

### 4.5 Paper (`src/fathom/paper/`)

- Symbols: BTCUSDT, ETHUSDT
- One trend rule (e.g. close above/below simple MA crossover)
- Apply fee rate + slippage bps on fills
- Persist `paper_positions` / `paper_fills`

### 4.6 Settle (`src/fathom/settle/`)

- Pull resolutions for open Polymarket trades/forecasts
- Compute realized PnL
- Brier for AI `p` vs outcome; Brier for market price `m` at forecast time vs outcome
- Calibration buckets

### 4.7 Notify (`src/fathom/notify/`)

Telegram bot message with inline buttons: Take / Skip. Callback handled by Worker webhook verifying `X-Telegram-Bot-Api-Secret-Token`.

### 4.8 Jobs (`src/fathom/jobs/`)

CLI entrypoints writing `job_runs`:

- `scan` — Polymarket ingest → filter → research → risk → notify
- `cex_paper` — klines → signal → paper fill
- `settle` — resolutions → outcomes + Brier

### 4.9 Worker (`web/`)

- SSR pages: candidates, journal, paper equity, calibration, LLM spend
- Manual fill form (token/header or Access-gated)
- Telegram webhook
- Cloudflare Access in front of panel routes (document setup; webhook excluded)

## 5. Data model

Tables (all strategy rows include `strategy`, `strategy_version` where applicable):

- `markets`, `market_snapshots` (retention 7 days)
- `candidates`
- `forecasts` (`p`, `m`, rationale, counter, model, prompt_version, tokens, cost, `snapshot_id`)
- `decisions` (take/skip, suggested size, risk verdict, source)
- `trades` (manual fill price, qty, fees)
- `outcomes` (result, pnl, brier_ai, brier_market)
- `paper_positions`, `paper_fills`
- `llm_usage` (daily aggregates)
- `job_runs`

## 6. Configuration

Environment variables (non-exhaustive):

- `DATABASE_URL` / Supabase connection
- `OPENCODE_API_KEY`, `OPENCODE_GO_BASE` (default `https://opencode.ai/inference/go`)
- `LLM_DAILY_BUDGET_USD`, `LLM_MAX_ESTIMATES_PER_RUN`
- `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `TELEGRAM_WEBHOOK_SECRET`
- `BANKROLL_USD`, risk fractions
- Filter thresholds
- `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` (Worker)

## 7. Security

- No exchange/wallet private keys in v0
- Service role key only in GitHub Secrets and Worker secrets
- Panel behind Cloudflare Access
- Telegram webhook secret token verification

## 8. Testing

- pytest: filters, risk, paper fees, Brier/calibration, LLM JSON validation
- Adapter fixtures from recorded JSON (no live network in unit tests)
- Worker: typecheck + webhook secret verification unit test

## 9. Acceptance (two weeks post-deploy)

- Cron jobs stable; low `job_runs` failure rate
- Every researched candidate has `p`, rationale, cost, frozen snapshot
- Manual Polymarket journal entries settled with AI vs market Brier visible on panel
- Paper equity curve after fees
- LLM spend never exceeds daily cap

## 10. Spec self-review

- No TBD placeholders for v0 scope
- Architecture matches three-service free stack without Render
- Edge metric explicitly AI Brier vs market-price Brier
- Scope limited to Polymarket + CEX paper; news scraping deferred
