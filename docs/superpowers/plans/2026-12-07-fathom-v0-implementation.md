# Fathom v0 Implementation Plan

> **For agentic workers:** Implement task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship a free-stack Fathom v0 that scans Polymarket, researches shortlists via OpenCode Go, journals manual fills, runs BTC/ETH paper trading, and shows results on a Cloudflare Worker panel.

**Architecture:** GitHub Actions runs Python jobs; Supabase stores state; one Hono Worker serves the panel, fill form, and Telegram webhook. Scripts filter markets; AI estimates only top-N candidates; risk code sizes and gates.

**Tech Stack:** Python 3.12 + uv + httpx + psycopg + pydantic; Supabase SQL migrations; Hono + Wrangler on Cloudflare Workers; GitHub Actions cron; OpenCode Go inference API; Telegram Bot API.

## Global Constraints

- Free stack only: GHA + Supabase + Cloudflare (no Render, no VPS in v0)
- No live auto-trading; no private keys
- LLM proposes; risk module decides size/allow
- Pure SQL schema shared by Python and Worker
- AI edge metric: Brier(AI) vs Brier(market price at forecast time)

---

## File map

| Path | Responsibility |
|------|----------------|
| `pyproject.toml` | Package metadata, deps, ruff/pytest |
| `src/fathom/core/config.py` | Settings |
| `src/fathom/core/models.py` | Domain pydantic models |
| `src/fathom/db/*.py` | psycopg helpers |
| `src/fathom/adapters/*.py` | Market adapters |
| `src/fathom/scan/filters.py` | Rule filters |
| `src/fathom/research/*.py` | OpenCode Go + budget |
| `src/fathom/risk/sizing.py` | Risk pure functions |
| `src/fathom/paper/engine.py` | Paper trading |
| `src/fathom/settle/metrics.py` | Settlement + Brier |
| `src/fathom/notify/telegram.py` | Telegram push |
| `src/fathom/jobs/*.py` | CLI jobs |
| `supabase/migrations/*.sql` | Schema |
| `web/` | Hono Worker |
| `.github/workflows/*.yml` | CI + cron |
| `tests/` | pytest |

---

### Task 1: Scaffold repo

**Files:** `pyproject.toml`, `src/fathom/__init__.py`, `web/package.json`, `web/wrangler.toml`, `supabase/config.toml`, `.gitignore`, `.env.example`, `README.md` stub, `.github/workflows/ci.yml`

- [ ] Create uv/Python package layout with ruff + pytest
- [ ] Create minimal Hono Worker package
- [ ] Init supabase folder with config
- [ ] Add CI workflow (ruff, pytest, worker typecheck)
- [ ] Commit

### Task 2: Schema migrations

**Files:** `supabase/migrations/20261207000000_init.sql`

- [ ] Create all tables from spec
- [ ] Indexes on market_id, created_at, strategy
- [ ] Commit

### Task 3: Core models + config + db

**Files:** `src/fathom/core/*`, `src/fathom/db/*`

- [ ] Settings via pydantic-settings
- [ ] Domain models
- [ ] Connection + repository helpers
- [ ] Tests for config defaults
- [ ] Commit

### Task 4: Adapters + fixtures

**Files:** `src/fathom/adapters/*`, `tests/fixtures/*`, `tests/test_adapters.py`

- [ ] Protocol + Polymarket + CEX spot
- [ ] Fixture-based tests
- [ ] Commit

### Task 5: Filters + risk

**Files:** `src/fathom/scan/filters.py`, `src/fathom/risk/sizing.py`, tests

- [ ] Write failing tests first
- [ ] Implement filters and risk
- [ ] Commit

### Task 6: Research + budget

**Files:** `src/fathom/research/*`, tests with mocked httpx

- [ ] Client, prompts, budget, validation
- [ ] Commit

### Task 7: Paper + settle

**Files:** `src/fathom/paper/*`, `src/fathom/settle/*`, tests

- [ ] Paper engine with fees/slippage
- [ ] Brier AI vs market
- [ ] Commit

### Task 8: Telegram notify + jobs

**Files:** `src/fathom/notify/telegram.py`, `src/fathom/jobs/*`

- [ ] Push with inline buttons
- [ ] scan / cex_paper / settle CLIs + job_runs
- [ ] Commit

### Task 9: Worker panel

**Files:** `web/src/**`

- [ ] SSR pages, fill form, telegram webhook secret check
- [ ] Commit

### Task 10: Deploy wiring + README

**Files:** `.github/workflows/scan.yml`, `cex_paper.yml`, `settle.yml`, `README.md`

- [ ] Cron workflows
- [ ] Full setup docs (Supabase, secrets, Access, Telegram, `fathom.mopplo.com`)
- [ ] Commit
