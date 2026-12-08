# Fathom

Multi-market research and paper-validation system.  
**v0** runs on a free stack: GitHub Actions (compute) + Supabase (Postgres) + Cloudflare Worker (panel / Telegram webhook). No unattended live trading.

## What v0 proves

1. Rule filters produce a short Polymarket candidate list (mid-price band 0.15–0.85; lottery tickets excluded).
2. OpenCode Go estimates probability `p` only on that shortlist (budget-capped).
3. After settlement, **AI Brier vs market-price Brier** shows whether there is edge.
4. Manual fills can be journaled.
5. BTC/ETH spot paper trading (MA crossover) records fee-adjusted fills.

## Architecture

```text
GitHub Actions cron  →  Python jobs (scan / cex_paper / settle)  →  Supabase
Human  ↔  Cloudflare Worker (panel, fill form, Telegram webhook)  ↔  Supabase
```

Docs:

- Design: [docs/superpowers/specs/2026-12-07-fathom-v0-design.md](docs/superpowers/specs/2026-12-07-fathom-v0-design.md)
- Implementation plan: [docs/superpowers/plans/2026-12-07-fathom-v0-implementation.md](docs/superpowers/plans/2026-12-07-fathom-v0-implementation.md)

## Local development

### Python

```bash
cp .env.example .env
uv sync --extra dev
uv run ruff check src tests
uv run pytest -q
```

Job CLIs (need `DATABASE_URL`):

```bash
uv run fathom-scan
uv run fathom-cex-paper
uv run fathom-settle
```

### Database (Supabase)

```bash
# Install Supabase CLI, then:
supabase start
supabase db reset   # applies supabase/migrations
```

Point `DATABASE_URL` at the local Postgres URL printed by `supabase status` (often `postgresql://postgres:postgres@127.0.0.1:54322/postgres`).

### Worker panel (v0.2 geek board)

Single-screen Preact board (`web/app`) with PRED / CRYPTO / CHAIN lanes. Browser connects directly to Polymarket CLOB WS and Binance vision trade WS for live prices; scan cron still discovers the watchlist. Deploy from `web/` (monorepo root is not the Worker root):

```bash
cd web
npm install
npm run build          # vite → dist/
npx wrangler dev       # serves Worker API + assets
# production:
npm run deploy         # vite build && wrangler deploy
```

If Cloudflare Git integration builds this Worker, set **Root directory** = `web`, **Build command** = `npm run build`.

Set secrets for production:

```bash
cd web
npx wrangler secret put SUPABASE_URL
npx wrangler secret put SUPABASE_SERVICE_ROLE_KEY
npx wrangler secret put TELEGRAM_BOT_TOKEN
npx wrangler secret put TELEGRAM_WEBHOOK_SECRET
npx wrangler secret put FILL_FORM_TOKEN
npm run deploy
```

Also run [`supabase/migrations/20261208000000_grants.sql`](supabase/migrations/20261208000000_grants.sql) so PostgREST roles can read tables.

Bind custom domain `fathom.mopplo.com` in the Cloudflare dashboard (Workers → Triggers → Custom Domains).

Put **Cloudflare Access** in front of the panel routes. Exclude `/telegram/webhook` and optionally `/api/*` from Access as needed; verify `X-Telegram-Bot-Api-Secret-Token` on the webhook (already implemented).

## Production setup checklist

1. Create a Supabase project; run migrations (`supabase db push` or SQL editor with `supabase/migrations/20261207000000_init.sql`).
2. Create Telegram bot; set webhook to `https://fathom.mopplo.com/telegram/webhook` with `secret_token`.
3. Add GitHub secrets: `DATABASE_URL`, `OPENCODE_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`.
   - For **GitHub Actions**, set `DATABASE_URL` to the Supabase **Session pooler** URI
     (Dashboard → Connect → Connection pooling → Session mode), **not** the direct
     `db.<ref>.supabase.co:5432` URL. Direct connections often resolve to IPv6 and
     fail on Actions with `Network is unreachable`.
   - Pooler user is usually `postgres.<project-ref>` and port **6543**.
4. Optional repo variables: `BANKROLL_USD`, `LLM_DAILY_BUDGET_USD`, `CATEGORY_BLACKLIST`, `CEX_KLINES_BASE`,
   `SCAN_TARGET_MARKETS` (default 40), `SCAN_MAX_PAGES` (default 5), `MAX_HOURS_TO_END` (default 2160 / 90 days).
   Scan pages Gamma by volume/liquidity and only keeps markets already in the price band before filtering.
5. Enable Actions workflows: `scan.yml`, `cex_paper.yml`, `settle.yml`.
6. Deploy Worker; configure Access + custom domain.

If `candidates` stays 0, check `job_runs.detail` reject counters (`reject_price_band`, `reject_hours`, …)
and raise `SCAN_MAX_PAGES` or loosen `MAX_HOURS_TO_END` — do **not** drop `MIN_PRICE` to harvest lottery tickets.

## Security (v0)

- No exchange or wallet private keys.
- Supabase service role key only in Worker secrets / CI secrets.
- Fill form requires `FILL_FORM_TOKEN`.
- LLM spend hard-capped per day via `llm_usage` + settings.

## License

Private / all rights reserved unless otherwise noted.
