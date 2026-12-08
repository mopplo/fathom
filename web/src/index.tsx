import { Hono } from "hono";
import type { Child } from "hono/jsx";
import type { Env } from "./env";
import { supabase } from "./db";
import { Layout } from "./layout";
import { parseCallbackData, verifyTelegramSecret } from "./telegram";

const app = new Hono<{ Bindings: Env }>();

function fmtDetail(detail: unknown): string {
  if (detail == null) return "";
  const raw = typeof detail === "string" ? detail : JSON.stringify(detail);
  return raw.length > 180 ? `${raw.slice(0, 177)}…` : raw;
}

function Empty(props: { children: Child }) {
  return <p class="empty">{props.children}</p>;
}

/** Diagnostic: confirms Worker can read the same DB Actions writes to. */
app.get("/api/db-check", async (c) => {
  const url = (c.env.SUPABASE_URL || "").trim();
  const key = (c.env.SUPABASE_SERVICE_ROLE_KEY || "").trim();
  const keyKind = key.startsWith("sb_secret_")
    ? "secret"
    : key.startsWith("sb_publishable_")
      ? "publishable"
      : key.startsWith("eyJ")
        ? "legacy_jwt"
        : key
          ? "unknown"
          : "missing";
  if (!url || !key) {
    return c.json(
      {
        ok: false,
        has_url: Boolean(url),
        key_kind: keyKind,
        error: "Missing SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY on Worker",
      },
      500,
    );
  }
  const db = supabase(c.env);
  const [jobs, cands] = await Promise.all([
    db.from("job_runs").select("id,job_name,status,started_at", { count: "exact" }).order("started_at", { ascending: false }).limit(3),
    db.from("candidates").select("id", { count: "exact", head: true }),
  ]);
  const err = jobs.error?.message || cands.error?.message || null;
  return c.json({
    ok: !err,
    has_url: true,
    project_host: (() => {
      try {
        return new URL(url).host;
      } catch {
        return "invalid_url";
      }
    })(),
    key_kind: keyKind,
    job_runs_count: jobs.count,
    candidates_count: cands.count,
    latest_jobs: jobs.data,
    error: err,
  });
});

app.get("/", async (c) => {
  const db = supabase(c.env);
  const [candRes, forecastRes, outcomeRes, jobs] = await Promise.all([
    db.from("candidates").select("*", { count: "exact", head: true }),
    db.from("forecasts").select("*", { count: "exact", head: true }),
    db.from("outcomes").select("*", { count: "exact", head: true }),
    db
      .from("job_runs")
      .select("job_name,status,started_at,error,detail")
      .order("started_at", { ascending: false })
      .limit(8),
  ]);
  const dbErrors = [candRes.error, forecastRes.error, outcomeRes.error, jobs.error]
    .filter(Boolean)
    .map((e) => e!.message);
  const jobRows = jobs.data ?? [];
  return c.html(
    <Layout title="Fathom" path="/">
      <div class="panel">
        <h1>Overview</h1>
        <p class="lede">Scan → research → journal → settle. Free-stack validation desk.</p>
        <div class="metrics">
          <div class="metric">
            <span class="label">Candidates</span>
            <span class="value">{candRes.count ?? 0}</span>
          </div>
          <div class="metric">
            <span class="label">Forecasts</span>
            <span class="value">{forecastRes.count ?? 0}</span>
          </div>
          <div class="metric">
            <span class="label">Outcomes</span>
            <span class="value">{outcomeRes.count ?? 0}</span>
          </div>
        </div>
        {dbErrors.length > 0 ? (
          <p class="alert">
            Supabase read error: {dbErrors.join(" · ")}. Check Worker secrets SUPABASE_URL /
            SUPABASE_SERVICE_ROLE_KEY.
          </p>
        ) : null}
      </div>
      <div class="panel">
        <h2>Recent jobs</h2>
        {jobRows.length === 0 && dbErrors.length === 0 ? (
          <Empty>
            No job_runs yet. If Actions scan succeeded, this Worker may point at a different Supabase
            project.
          </Empty>
        ) : (
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Job</th>
                  <th>Status</th>
                  <th>Started</th>
                  <th>Detail</th>
                  <th>Error</th>
                </tr>
              </thead>
              <tbody>
                {jobRows.map((j) => (
                  <tr>
                    <td class="mono">{j.job_name}</td>
                    <td>
                      <span
                        class={`status ${j.status === "ok" ? "ok" : j.status === "error" ? "bad" : ""}`}
                      >
                        {j.status}
                      </span>
                    </td>
                    <td class="mono">{j.started_at}</td>
                    <td class="detail">{fmtDetail(j.detail)}</td>
                    <td class="muted">{j.error ?? ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </Layout>,
  );
});

app.get("/candidates", async (c) => {
  const db = supabase(c.env);
  const [{ data: candidates, error: candErr }, forecastRes] = await Promise.all([
    db
      .from("candidates")
      .select("id,question,yes_price,liquidity,volume_24h,spread,category,passed_rules,created_at,market_id")
      .order("created_at", { ascending: false })
      .limit(50),
    db
      .from("forecasts")
      .select("id,question:candidates(question),p,m,confidence,created_at,market_id")
      .order("created_at", { ascending: false })
      .limit(50),
  ]);
  let forecasts: Array<Record<string, unknown>> | null = forecastRes.data as Array<
    Record<string, unknown>
  > | null;
  if (!forecasts && forecastRes.error) {
    const fallback = await db
      .from("forecasts")
      .select("id,p,m,confidence,created_at,market_id,rationale")
      .order("created_at", { ascending: false })
      .limit(50);
    forecasts = fallback.data as Array<Record<string, unknown>> | null;
  }

  const candRows = candidates ?? [];
  const forecastRows = forecasts ?? [];
  return c.html(
    <Layout title="Candidates — Fathom" path="/candidates">
      <div class="panel">
        <h1>Rule candidates</h1>
        <p class="lede">Mid-price markets that passed scan filters (before LLM).</p>
        {candErr ? <p class="alert">Supabase error: {candErr.message}</p> : null}
        {candRows.length === 0 && !candErr ? (
          <Empty>No candidates yet. Run the scan workflow on branch with the mid-price fetcher.</Empty>
        ) : (
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>When</th>
                  <th>Question</th>
                  <th class="num">yes</th>
                  <th class="num">liq</th>
                  <th class="num">vol</th>
                  <th class="num">spread</th>
                </tr>
              </thead>
              <tbody>
                {candRows.map((row) => (
                  <tr>
                    <td class="mono">{String(row.created_at)}</td>
                    <td>{String(row.question ?? row.market_id)}</td>
                    <td class="num mono">{Number(row.yes_price).toFixed(3)}</td>
                    <td class="num mono">{Number(row.liquidity).toFixed(0)}</td>
                    <td class="num mono">{Number(row.volume_24h).toFixed(0)}</td>
                    <td class="num mono">
                      {row.spread == null ? "—" : Number(row.spread).toFixed(3)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      <div class="panel">
        <h2>Forecasts</h2>
        <p class="lede">LLM probability estimates on the shortlist.</p>
        {forecastRows.length === 0 ? (
          <Empty>No forecasts yet. Needs OPENCODE_API_KEY and candidates from scan.</Empty>
        ) : (
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>When</th>
                  <th>Market</th>
                  <th class="num">p</th>
                  <th class="num">m</th>
                  <th class="num">edge</th>
                  <th class="num">conf</th>
                </tr>
              </thead>
              <tbody>
                {forecastRows.map((f: Record<string, unknown>) => {
                  const p = Number(f.p);
                  const m = Number(f.m);
                  return (
                    <tr>
                      <td class="mono">{String(f.created_at)}</td>
                      <td class="mono">{String(f.market_id)}</td>
                      <td class="num mono">{p.toFixed(3)}</td>
                      <td class="num mono">{m.toFixed(3)}</td>
                      <td class={`num mono ${p - m > 0 ? "ok" : "bad"}`}>{(p - m).toFixed(3)}</td>
                      <td class="num mono">{Number(f.confidence).toFixed(2)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </Layout>,
  );
});

app.get("/journal", async (c) => {
  const db = supabase(c.env);
  const [{ data: decisions }, { data: trades }] = await Promise.all([
    db.from("decisions").select("*").order("created_at", { ascending: false }).limit(40),
    db.from("trades").select("*").order("created_at", { ascending: false }).limit(40),
  ]);
  const decisionRows = decisions ?? [];
  const tradeRows = trades ?? [];
  return c.html(
    <Layout title="Journal — Fathom" path="/journal">
      <div class="panel">
        <h1>Decisions</h1>
        <p class="lede">Risk-checked proposals from scan.</p>
        {decisionRows.length === 0 ? (
          <Empty>No decisions logged yet.</Empty>
        ) : (
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Action</th>
                  <th class="num">Size</th>
                  <th>Risk</th>
                  <th>Source</th>
                </tr>
              </thead>
              <tbody>
                {decisionRows.map((d) => (
                  <tr>
                    <td class="mono">{d.id}</td>
                    <td>{d.action}</td>
                    <td class="num mono">${Number(d.suggested_size_usd).toFixed(2)}</td>
                    <td>
                      <span class={`status ${d.risk_allow ? "ok" : "bad"}`}>
                        {d.risk_allow ? "allow" : "deny"}
                      </span>{" "}
                      <span class="muted">{d.risk_reason}</span>
                    </td>
                    <td class="mono">{d.source}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      <div class="panel">
        <h2>Trades</h2>
        {tradeRows.length === 0 ? (
          <Empty>No manual fills yet. Use Log fill when you take a market.</Empty>
        ) : (
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>When</th>
                  <th>Market</th>
                  <th>Side</th>
                  <th class="num">Price</th>
                  <th class="num">Qty</th>
                  <th class="num">Notional</th>
                </tr>
              </thead>
              <tbody>
                {tradeRows.map((t) => (
                  <tr>
                    <td class="mono">{t.created_at}</td>
                    <td class="mono">{t.market_id}</td>
                    <td>{t.side}</td>
                    <td class="num mono">{Number(t.price).toFixed(4)}</td>
                    <td class="num mono">{Number(t.qty).toFixed(4)}</td>
                    <td class="num mono">${Number(t.notional_usd).toFixed(2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </Layout>,
  );
});

app.get("/paper", async (c) => {
  const db = supabase(c.env);
  const [{ data: positions }, { data: fills }] = await Promise.all([
    db.from("paper_positions").select("*"),
    db.from("paper_fills").select("*").order("created_at", { ascending: false }).limit(50),
  ]);
  let equity = 0;
  for (const f of fills ?? []) {
    const signed = f.side === "sell" ? 1 : -1;
    equity += signed * Number(f.price) * Number(f.qty) - Number(f.fee_usd);
  }
  const positionRows = positions ?? [];
  const fillRows = fills ?? [];
  return c.html(
    <Layout title="Paper — Fathom" path="/paper">
      <div class="panel">
        <h1>CEX paper</h1>
        <p class="lede">BTC/ETH MA crossover with fees and slippage.</p>
        <div class="metrics">
          <div class="metric">
            <span class="label">Realized cashflow</span>
            <span class={`value ${equity >= 0 ? "ok" : "bad"}`}>${equity.toFixed(2)}</span>
          </div>
        </div>
      </div>
      <div class="panel">
        <h2>Positions</h2>
        {positionRows.length === 0 ? (
          <Empty>No open paper positions.</Empty>
        ) : (
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Symbol</th>
                  <th>Side</th>
                  <th class="num">Qty</th>
                  <th class="num">Avg</th>
                </tr>
              </thead>
              <tbody>
                {positionRows.map((p) => (
                  <tr>
                    <td class="mono">{p.symbol}</td>
                    <td>{p.side}</td>
                    <td class="num mono">{Number(p.qty).toFixed(6)}</td>
                    <td class="num mono">{Number(p.avg_price).toFixed(2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      <div class="panel">
        <h2>Fills</h2>
        {fillRows.length === 0 ? (
          <Empty>No paper fills yet. Wait for the next cex_paper signal.</Empty>
        ) : (
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>When</th>
                  <th>Symbol</th>
                  <th>Side</th>
                  <th class="num">Price</th>
                  <th class="num">Fee</th>
                </tr>
              </thead>
              <tbody>
                {fillRows.map((f) => (
                  <tr>
                    <td class="mono">{f.created_at}</td>
                    <td class="mono">{f.symbol}</td>
                    <td>{f.side}</td>
                    <td class="num mono">{Number(f.price).toFixed(2)}</td>
                    <td class="num mono">{Number(f.fee_usd).toFixed(4)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </Layout>,
  );
});

app.get("/calibration", async (c) => {
  const db = supabase(c.env);
  const { data } = await db.from("outcomes").select("brier_ai,brier_market,outcome,created_at");
  const rows = data ?? [];
  const n = rows.length;
  const avgAi = n ? rows.reduce((s, r) => s + Number(r.brier_ai), 0) / n : null;
  const avgM = n ? rows.reduce((s, r) => s + Number(r.brier_market), 0) / n : null;
  const width = 320;
  const height = 120;
  const aiBar = avgAi == null ? 0 : Math.min(width, avgAi * width);
  const mBar = avgM == null ? 0 : Math.min(width, avgM * width);
  return c.html(
    <Layout title="Calibration — Fathom" path="/calibration">
      <div class="panel">
        <h1>AI vs market Brier</h1>
        <p class="lede">Lower is better. Settled forecasts: {n}.</p>
        <div class="metrics">
          <div class="metric">
            <span class="label">Mean Brier AI</span>
            <span class="value">{avgAi == null ? "—" : avgAi.toFixed(4)}</span>
          </div>
          <div class="metric">
            <span class="label">Mean Brier market</span>
            <span class="value">{avgM == null ? "—" : avgM.toFixed(4)}</span>
          </div>
        </div>
        <div style="margin-top:1.1rem">
          <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden="true">
            <text x="0" y="20" fill="#8d9aab" font-size="12" font-family="IBM Plex Sans, sans-serif">
              AI
            </text>
            <rect x="40" y="8" width={aiBar} height="16" fill="#3db8c5" rx="2" />
            <text x="0" y="56" fill="#8d9aab" font-size="12" font-family="IBM Plex Sans, sans-serif">
              Mkt
            </text>
            <rect x="40" y="44" width={mBar} height="16" fill="#3ecf8e" rx="2" />
          </svg>
        </div>
        {avgAi != null && avgM != null ? (
          <p class={avgAi < avgM ? "ok" : "bad"}>
            {avgAi < avgM
              ? "AI beats market baseline on Brier so far."
              : "AI not beating market baseline yet."}
          </p>
        ) : (
          <Empty>Need settled outcomes to compare.</Empty>
        )}
      </div>
    </Layout>,
  );
});

app.get("/llm", async (c) => {
  const db = supabase(c.env);
  const { data } = await db.from("llm_usage").select("*").order("usage_date", { ascending: false }).limit(30);
  const usageRows = data ?? [];
  return c.html(
    <Layout title="LLM spend — Fathom" path="/llm">
      <div class="panel">
        <h1>LLM usage</h1>
        <p class="lede">Daily OpenCode Go spend against the budget breaker.</p>
        {usageRows.length === 0 ? (
          <Empty>No LLM usage recorded yet.</Empty>
        ) : (
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Date</th>
                  <th class="num">Cost USD</th>
                  <th class="num">Calls</th>
                </tr>
              </thead>
              <tbody>
                {usageRows.map((r) => (
                  <tr>
                    <td class="mono">{r.usage_date}</td>
                    <td class="num mono">${Number(r.cost_usd).toFixed(4)}</td>
                    <td class="num mono">{r.calls}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </Layout>,
  );
});

app.get("/fills/new", (c) => {
  return c.html(
    <Layout title="Log fill — Fathom" path="/fills/new">
      <div class="panel">
        <h1>Manual fill</h1>
        <p class="lede">Journal a real Polymarket fill. Requires FILL_FORM_TOKEN.</p>
        <form method="post" action="/fills">
          <label>
            Token
            <input name="token" type="password" required autocomplete="current-password" />
          </label>
          <label>
            Decision ID (optional)
            <input name="decision_id" type="number" />
          </label>
          <label>
            Forecast ID (optional)
            <input name="forecast_id" type="number" />
          </label>
          <label>
            Venue
            <input name="venue" value="polymarket" required />
          </label>
          <label>
            Market ID
            <input name="market_id" required />
          </label>
          <label>
            Side
            <select name="side">
              <option value="yes">yes</option>
              <option value="no">no</option>
            </select>
          </label>
          <label>
            Price
            <input name="price" type="number" step="0.0001" required />
          </label>
          <label>
            Qty
            <input name="qty" type="number" step="0.0001" required />
          </label>
          <label>
            Fee USD
            <input name="fee_usd" type="number" step="0.0001" value="0" />
          </label>
          <button type="submit">Save fill</button>
        </form>
      </div>
    </Layout>,
  );
});

app.post("/fills", async (c) => {
  const body = await c.req.parseBody();
  const token = String(body.token ?? "");
  if (!c.env.FILL_FORM_TOKEN || token !== c.env.FILL_FORM_TOKEN) {
    return c.text("Unauthorized", 401);
  }
  const price = Number(body.price);
  const qty = Number(body.qty);
  const fee = Number(body.fee_usd ?? 0);
  const notional = price * qty;
  const db = supabase(c.env);
  const { error } = await db.from("trades").insert({
    decision_id: body.decision_id ? Number(body.decision_id) : null,
    forecast_id: body.forecast_id ? Number(body.forecast_id) : null,
    venue: String(body.venue),
    market_id: String(body.market_id),
    side: String(body.side),
    price,
    qty,
    notional_usd: notional,
    fee_usd: fee,
    settled: false,
    strategy: "polymarket_prob",
    strategy_version: "v0.1.0",
  });
  if (error) return c.text(error.message, 500);
  return c.redirect("/journal");
});

app.post("/telegram/webhook", async (c) => {
  const header = c.req.header("X-Telegram-Bot-Api-Secret-Token");
  if (!verifyTelegramSecret(header, c.env.TELEGRAM_WEBHOOK_SECRET)) {
    return c.text("forbidden", 403);
  }
  const update = await c.req.json<{
    callback_query?: { id: string; data?: string; message?: { chat: { id: number }; message_id: number } };
  }>();
  const cb = update.callback_query;
  if (!cb?.data) return c.json({ ok: true });
  const parsed = parseCallbackData(cb.data);
  if (!parsed) return c.json({ ok: true });
  const db = supabase(c.env);
  await db
    .from("decisions")
    .update({ action: parsed.action, source: "telegram", updated_at: new Date().toISOString() })
    .eq("id", parsed.decisionId);

  if (c.env.TELEGRAM_BOT_TOKEN) {
    await fetch(`https://api.telegram.org/bot${c.env.TELEGRAM_BOT_TOKEN}/answerCallbackQuery`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        callback_query_id: cb.id,
        text: parsed.action === "take" ? "Marked take" : "Marked skip",
      }),
    });
  }
  return c.json({ ok: true });
});

export default app;
