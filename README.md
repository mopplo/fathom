# Fathom

Multi-market research and **automated paper / micro-live** execution OS.  
Runs on a free stack: GitHub Actions (scan/settle) + Supabase + Cloudflare Worker (board) + Fly/Oracle (`fathom-exec` loop with paper + CHAIN DexScreener scan). Live CRYPTO spot is gated and optional.

**v0.4 board:** Overview (pipeline heartbeats + funnel), PRED/CRYPTO/CHAIN inspectors (book/depth/sparklines), CHAIN via DexScreener.

## What it proves

1. Rule filters produce a short Polymarket candidate list (mid-price band 0.15–0.85).
2. OpenCode Go estimates probability `p` on that shortlist (budget-capped).
3. After settlement, **AI Brier vs market-price Brier** shows whether there is edge.
4. **Execution layer (v0.3):** shared RiskGate + ledger (`exec_*`); paper for CRYPTO MA + PRED edge; optional CRYPTO micro-live behind a hard gate.
5. Manual fills can still be journaled; CHAIN lane remains feed/execution-free in v0.3.

## Architecture

```text
GitHub Actions cron  →  fathom-scan / fathom-exec (paper) / fathom-settle  →  Supabase
Local/VPS            →  fathom-exec --live   (CRYPTO only, gated)
Human  ↔  Cloudflare Worker board + Telegram  ↔  Supabase
Browser  ↔  Polymarket CLOB WS + Binance vision WS (ticks)
```

Docs:

- Strategy framework and terminal UI (current `dev`): [docs/strategy-framework.md](docs/strategy-framework.md)
- v0.3 execution design: [docs/superpowers/specs/2026-12-14-fathom-v0.3-execution-design.md](docs/superpowers/specs/2026-12-14-fathom-v0.3-execution-design.md)
- v0.3 plan: [docs/superpowers/plans/2026-12-14-fathom-v0.3-execution.md](docs/superpowers/plans/2026-12-14-fathom-v0.3-execution.md)
- v0.2 board: [docs/superpowers/specs/2026-12-08-fathom-v0.2-geek-board-design.md](docs/superpowers/specs/2026-12-08-fathom-v0.2-geek-board-design.md)

## Local development

### Python

```bash
cp .env.example .env
uv sync --extra dev
# optional live deps:
uv sync --extra dev --extra live
uv run ruff check src tests
uv run pytest -q
# Integration tests (optional; skipped without this env):
# FATHOM_TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:54322/postgres uv run pytest -q
```

Job CLIs (need `DATABASE_URL`):

```bash
uv run fathom-scan
uv run fathom-exec --mode paper --strategies cex_ma,pred_edge
uv run fathom-cex-paper          # alias → cex_ma paper only
uv run fathom-chain-scan         # DexScreener → chain_pairs / chain_signals
uv run fathom-settle
```

Apply migrations including `20261215000000_chain.sql` on Supabase before CHAIN lane works. Fly `--loop` runs chain_scan every `CHAIN_SCAN_SECONDS` (default 300) without stopping paper on failure.

### Database (Supabase)

```bash
supabase start
supabase db reset   # applies supabase/migrations including 20261214000000_exec.sql
```

### Worker board

```bash
cd web
npm install
npm run build
npx wrangler dev
# production:
npm run deploy
```

If Cloudflare Git builds this Worker: **Root directory** = `web`, Build = `npm run build`, Deploy = `npx wrangler deploy`.

Secrets: `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, `TELEGRAM_ALLOWED_CHAT_IDS` (comma-separated; empty denies all bot commands), `FILL_FORM_TOKEN`.

## Execution modes

| Mode | Where | Strategies |
|------|--------|------------|
| `paper` (default) | GHA `exec_paper.yml` every 15m | `cex_ma`, `pred_edge` |
| `live` | Local/VPS `fathom-exec --live --strategies cex_ma --loop` | CRYPTO only |
| `off` / halt | Board `POST /api/controls` or Telegram `/pause` `/kill` | all |

**Halt is reduce-only:** new buys are blocked; strategy sell/flatten signals still run so open positions can exit. Daily loss limit uses realized fill PnL (not cashflow).

**Forecast cooldown:** `FORECAST_COOLDOWN_HOURS` (default 24) skips re-estimating a market that already has a recent forecast.

**Live gate (all required):** `EXEC_LIVE_ENABLED=1`, DB `exec_controls.mode=live`, ≥14 days + ≥20 **closed** paper sells with positive paper PnL.

**Micro-live defaults:** bankroll $100, max order $10 (lower `max_order_usd` in DB before going live), daily loss $5 (auto-halt), max 3 positions, whitelist `BTCUSDT,ETHUSDT`. Prefer `BINANCE_TESTNET=1` for at least 7 days first.

### Live / always-on runner (Fly or Oracle)

Paper can stay on GHA. For a 7×24 tick loop (paper or live), deploy the Docker/systemd runner:

- Guide: [docs/deploy-live-runner.md](docs/deploy-live-runner.md)
- [`Dockerfile`](Dockerfile) + [`fly.toml`](fly.toml) (region `nrt`, `--ha=false`)
- Oracle: [`deploy/oracle/fathom-exec.service`](deploy/oracle/fathom-exec.service)

Quick Fly (paper loop first):

```bash
fly auth login
fly secrets set DATABASE_URL="..." EXEC_LIVE_ENABLED=0 BINANCE_TESTNET=1
fly deploy --ha=false
```

Live CRYPTO checklist:

1. Paper ≥14 days with positive PnL in `exec_*`.
2. Secrets: `BINANCE_API_KEY` / `SECRET`, `BINANCE_TESTNET=1`, `EXEC_LIVE_ENABLED=1`.
3. SQL: `UPDATE exec_controls SET mode='live', max_order_usd=10 WHERE strategy='cex_ma_paper';`
4. `EXEC_ARGS=--live --strategies cex_ma --loop` then redeploy / restart.
5. Telegram `/kill` or board halt; only then flip `BINANCE_TESTNET=0` with tiny bankroll.

Fly Free plan needs a **card** for always-on (~$5/mo credit); without it Machines stop after ~5 minutes.

## Production checklist

1. Supabase: apply all migrations (init + grants + exec + chain + `20261216000000_exec_fixes` + `20261216010000_scan_fixes`).
2. GitHub secrets: `DATABASE_URL` (Session pooler), `OPENCODE_API_KEY` (OpenRouter or OpenCode key), Telegram vars.
   - OpenRouter free models (default in `scan.yml`): repo **Variables**
     `OPENCODE_GO_BASE=https://openrouter.ai/api/v1`,
     `OPENCODE_CHAT_MODEL=openrouter/free` (or any `:free` model id),
     `LLM_SKIP_TRIAGE=1`.
3. Enable workflows: `scan.yml`, `exec_paper.yml`, `settle.yml` (`cex_paper.yml` remains as legacy alias).
4. Deploy Worker; Cloudflare Access on panel; webhook secret on `/telegram/webhook`.
5. Do **not** put Binance keys in GitHub Actions.

## Security

- Live keys only on the machine running `--live`.
- UI cannot set `mode=live` (CLI/SQL only).
- Fill / controls require `FILL_FORM_TOKEN`.
- LLM spend hard-capped via `llm_usage`.

## License

Private / all rights reserved unless otherwise noted.
