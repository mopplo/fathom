import { Hono } from "hono";
import type { Env } from "./env";
import { supabase } from "./db";
import { Layout } from "./layout";
import { parseCallbackData, verifyTelegramSecret } from "./telegram";

const app = new Hono<{ Bindings: Env }>();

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
  return c.html(
    <Layout title="Fathom">
      <div class="card">
        <h1>Overview</h1>
        <p class="muted">Free-stack validation: scan → research → journal → settle.</p>
        <p>
          Candidates: <strong>{candRes.count ?? 0}</strong> · Forecasts:{" "}
          <strong>{forecastRes.count ?? 0}</strong> · Outcomes: <strong>{outcomeRes.count ?? 0}</strong>
        </p>
        {dbErrors.length > 0 ? (
          <p class="bad">
            Supabase read error: {dbErrors.join(" · ")}. Check Worker secrets SUPABASE_URL /
            SUPABASE_SERVICE_ROLE_KEY.
          </p>
        ) : null}
      </div>
      <div class="card">
        <h2>Recent jobs</h2>
        {(jobs.data ?? []).length === 0 && dbErrors.length === 0 ? (
          <p class="muted">No job_runs rows. If Actions scan succeeded, Worker may be on a different Supabase project.</p>
        ) : null}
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
            {(jobs.data ?? []).map((j) => (
              <tr>
                <td>{j.job_name}</td>
                <td class={j.status === "ok" ? "ok" : j.status === "error" ? "bad" : ""}>{j.status}</td>
                <td>{j.started_at}</td>
                <td class="muted">{j.detail ? JSON.stringify(j.detail) : ""}</td>
                <td class="muted">{j.error ?? ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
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

  return c.html(
    <Layout title="Candidates — Fathom">
      <div class="card">
        <h1>Rule candidates</h1>
        {candErr ? <p class="bad">Supabase error: {candErr.message}</p> : null}
        <table>
          <thead>
            <tr>
              <th>When</th>
              <th>Question</th>
              <th>yes</th>
              <th>liq</th>
              <th>vol</th>
              <th>spread</th>
            </tr>
          </thead>
          <tbody>
            {(candidates ?? []).map((row) => (
              <tr>
                <td>{String(row.created_at)}</td>
                <td>{String(row.question ?? row.market_id)}</td>
                <td>{Number(row.yes_price).toFixed(3)}</td>
                <td>{Number(row.liquidity).toFixed(0)}</td>
                <td>{Number(row.volume_24h).toFixed(0)}</td>
                <td>{row.spread == null ? "—" : Number(row.spread).toFixed(3)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div class="card">
        <h1>Forecasts</h1>
        <table>
          <thead>
            <tr>
              <th>When</th>
              <th>Market</th>
              <th>p</th>
              <th>m</th>
              <th>edge</th>
              <th>conf</th>
            </tr>
          </thead>
          <tbody>
            {(forecasts ?? []).map((f: Record<string, unknown>) => {
              const p = Number(f.p);
              const m = Number(f.m);
              return (
                <tr>
                  <td>{String(f.created_at)}</td>
                  <td>{String(f.market_id)}</td>
                  <td>{p.toFixed(3)}</td>
                  <td>{m.toFixed(3)}</td>
                  <td class={p - m > 0 ? "ok" : "bad"}>{(p - m).toFixed(3)}</td>
                  <td>{Number(f.confidence).toFixed(2)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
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
  return c.html(
    <Layout title="Journal — Fathom">
      <div class="card">
        <h1>Decisions</h1>
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>Action</th>
              <th>Size</th>
              <th>Risk</th>
              <th>Source</th>
            </tr>
          </thead>
          <tbody>
            {(decisions ?? []).map((d) => (
              <tr>
                <td>{d.id}</td>
                <td>{d.action}</td>
                <td>${Number(d.suggested_size_usd).toFixed(2)}</td>
                <td>{d.risk_allow ? "allow" : "deny"} — {d.risk_reason}</td>
                <td>{d.source}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div class="card">
        <h1>Trades</h1>
        <table>
          <thead>
            <tr>
              <th>When</th>
              <th>Market</th>
              <th>Side</th>
              <th>Price</th>
              <th>Qty</th>
              <th>Notional</th>
            </tr>
          </thead>
          <tbody>
            {(trades ?? []).map((t) => (
              <tr>
                <td>{t.created_at}</td>
                <td>{t.market_id}</td>
                <td>{t.side}</td>
                <td>{Number(t.price).toFixed(4)}</td>
                <td>{Number(t.qty).toFixed(4)}</td>
                <td>${Number(t.notional_usd).toFixed(2)}</td>
              </tr>
            ))}
          </tbody>
        </table>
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
  return c.html(
    <Layout title="Paper — Fathom">
      <div class="card">
        <h1>CEX paper</h1>
        <p>
          Approx realized cashflow (sells − buys − fees):{" "}
          <strong class={equity >= 0 ? "ok" : "bad"}>${equity.toFixed(2)}</strong>
        </p>
      </div>
      <div class="card">
        <h2>Positions</h2>
        <table>
          <thead>
            <tr>
              <th>Symbol</th>
              <th>Side</th>
              <th>Qty</th>
              <th>Avg</th>
            </tr>
          </thead>
          <tbody>
            {(positions ?? []).map((p) => (
              <tr>
                <td>{p.symbol}</td>
                <td>{p.side}</td>
                <td>{Number(p.qty).toFixed(6)}</td>
                <td>{Number(p.avg_price).toFixed(2)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div class="card">
        <h2>Fills</h2>
        <table>
          <thead>
            <tr>
              <th>When</th>
              <th>Symbol</th>
              <th>Side</th>
              <th>Price</th>
              <th>Fee</th>
            </tr>
          </thead>
          <tbody>
            {(fills ?? []).map((f) => (
              <tr>
                <td>{f.created_at}</td>
                <td>{f.symbol}</td>
                <td>{f.side}</td>
                <td>{Number(f.price).toFixed(2)}</td>
                <td>{Number(f.fee_usd).toFixed(4)}</td>
              </tr>
            ))}
          </tbody>
        </table>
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
    <Layout title="Calibration — Fathom">
      <div class="card">
        <h1>AI vs market Brier</h1>
        <p class="muted">Lower is better. Settled forecasts: {n}</p>
        <p>
          Mean Brier AI: <strong>{avgAi == null ? "—" : avgAi.toFixed(4)}</strong>
        </p>
        <p>
          Mean Brier market: <strong>{avgM == null ? "—" : avgM.toFixed(4)}</strong>
        </p>
        <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`}>
          <text x="0" y="20" fill="#8b9aab" font-size="12">
            AI
          </text>
          <rect x="40" y="8" width={aiBar} height="16" fill="#6db3f2" />
          <text x="0" y="56" fill="#8b9aab" font-size="12">
            Mkt
          </text>
          <rect x="40" y="44" width={mBar} height="16" fill="#3dd68c" />
        </svg>
        {avgAi != null && avgM != null ? (
          <p class={avgAi < avgM ? "ok" : "bad"}>
            {avgAi < avgM ? "AI beats market baseline on Brier so far." : "AI not beating market baseline yet."}
          </p>
        ) : (
          <p class="muted">Need settled outcomes to compare.</p>
        )}
      </div>
    </Layout>,
  );
});

app.get("/llm", async (c) => {
  const db = supabase(c.env);
  const { data } = await db.from("llm_usage").select("*").order("usage_date", { ascending: false }).limit(30);
  return c.html(
    <Layout title="LLM spend — Fathom">
      <div class="card">
        <h1>LLM usage</h1>
        <table>
          <thead>
            <tr>
              <th>Date</th>
              <th>Cost USD</th>
              <th>Calls</th>
            </tr>
          </thead>
          <tbody>
            {(data ?? []).map((r) => (
              <tr>
                <td>{r.usage_date}</td>
                <td>${Number(r.cost_usd).toFixed(4)}</td>
                <td>{r.calls}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Layout>,
  );
});

app.get("/fills/new", (c) => {
  return c.html(
    <Layout title="Log fill — Fathom">
      <div class="card">
        <h1>Manual fill</h1>
        <form method="post" action="/fills">
          <label>
            Token
            <input name="token" type="password" required />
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
