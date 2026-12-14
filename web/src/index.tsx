import { Hono } from "hono";
import type { Env } from "./env";
import { supabase } from "./db";
import { hoursToEnd, laneForVenue, liveEdge, parseClobTokenIds } from "./board";
import { parseCallbackData, parseExecTextCommand, verifyTelegramSecret } from "./telegram";

const app = new Hono<{ Bindings: Env }>();

function requireFillToken(c: { req: { header: (n: string) => string | undefined }; env: Env }, bodyToken?: string) {
  const header = c.req.header("x-fathom-token") || bodyToken || "";
  return Boolean(c.env.FILL_FORM_TOKEN && header === c.env.FILL_FORM_TOKEN);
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
    db
      .from("job_runs")
      .select("id,job_name,status,started_at", { count: "exact" })
      .order("started_at", { ascending: false })
      .limit(3),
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

app.get("/api/board", async (c) => {
  const db = supabase(c.env);
  const [{ data: candidates, error: cErr }, { data: forecasts }, { data: decisions }, { data: markets }] =
    await Promise.all([
      db
        .from("candidates")
        .select(
          "id,venue,market_id,question,yes_price,liquidity,volume_24h,spread,hours_to_end,category,created_at",
        )
        .eq("venue", "polymarket")
        .order("created_at", { ascending: false })
        .limit(80),
      db
        .from("forecasts")
        .select("id,candidate_id,venue,market_id,p,m,rationale,counterargument,confidence,created_at")
        .order("created_at", { ascending: false })
        .limit(200),
      db
        .from("decisions")
        .select("id,forecast_id,venue,market_id,action,suggested_size_usd,risk_allow,risk_reason,updated_at")
        .order("updated_at", { ascending: false })
        .limit(200),
      db.from("markets").select("venue,market_id,end_time,raw,category").eq("venue", "polymarket").limit(500),
    ]);

  if (cErr) return c.json({ error: cErr.message, items: [] }, 500);

  const marketById = new Map((markets ?? []).map((m) => [`${m.venue}:${m.market_id}`, m]));
  const forecastByMarket = new Map<string, NonNullable<typeof forecasts>[number]>();
  for (const f of forecasts ?? []) {
    const key = `${f.venue}:${f.market_id}`;
    if (!forecastByMarket.has(key)) forecastByMarket.set(key, f);
  }
  const decisionByForecast = new Map<number, NonNullable<typeof decisions>[number]>();
  for (const d of decisions ?? []) {
    if (d.forecast_id != null && !decisionByForecast.has(Number(d.forecast_id))) {
      decisionByForecast.set(Number(d.forecast_id), d);
    }
  }

  const items = (candidates ?? []).map((row) => {
    const key = `${row.venue}:${row.market_id}`;
    const market = marketById.get(key);
    const forecast = forecastByMarket.get(key);
    const decision = forecast ? decisionByForecast.get(forecast.id) : undefined;
    const tokenIds = parseClobTokenIds(market?.raw);
    const end = market?.end_time as string | undefined;
    const ttl = row.hours_to_end ?? hoursToEnd(end);
    const p = forecast?.p ?? null;
    const m = forecast?.m ?? row.yes_price ?? null;
    return {
      lane: laneForVenue(row.venue),
      tag: row.category || market?.category || null,
      candidate_id: row.id,
      venue: row.venue,
      market_id: row.market_id,
      question: row.question,
      yes_price: row.yes_price,
      liquidity: row.liquidity,
      volume_24h: row.volume_24h,
      spread: row.spread,
      hours_to_end: ttl,
      end_time: end ?? null,
      token_ids: tokenIds,
      yes_token_id: tokenIds[0] ?? null,
      forecast: forecast
        ? {
            id: forecast.id,
            p: forecast.p,
            m: forecast.m,
            edge: liveEdge(forecast.p, forecast.m),
            rationale: forecast.rationale,
            counterargument: forecast.counterargument,
            confidence: forecast.confidence,
            created_at: forecast.created_at,
          }
        : null,
      decision: decision
        ? {
            id: decision.id,
            action: decision.action,
            suggested_size_usd: decision.suggested_size_usd,
            risk_allow: decision.risk_allow,
            risk_reason: decision.risk_reason,
          }
        : null,
      created_at: row.created_at,
      m,
      p,
      edge: liveEdge(p, m),
    };
  });

  return c.json({
    lane: "PRED",
    generated_at: new Date().toISOString(),
    items,
  });
});

app.get("/api/crypto", async (c) => {
  const db = supabase(c.env);
  const [{ data: execPositions }, { data: paperPositions }, { data: fills }, { data: execFills }] =
    await Promise.all([
      db.from("exec_positions").select("*").eq("lane", "CRYPTO"),
      db.from("paper_positions").select("*"),
      db.from("paper_fills").select("*").order("created_at", { ascending: false }).limit(50),
      db
        .from("exec_fills")
        .select("*, exec_orders!inner(side,symbol_or_market,lane,strategy,mode)")
        .order("created_at", { ascending: false })
        .limit(50),
    ]);
  const positions =
    (execPositions ?? []).length > 0
      ? (execPositions ?? []).map((p) => ({
          symbol: p.symbol_or_market,
          side: p.side,
          qty: p.qty,
          avg_price: p.avg_price,
          strategy: p.strategy,
          mode: p.mode,
          realized_pnl_usd: p.realized_pnl_usd,
        }))
      : (paperPositions ?? []);
  let equity = 0;
  const fillRows = (fills ?? []).length
    ? fills ?? []
    : (execFills ?? []).map((f) => {
        const o = f.exec_orders as { side?: string } | null;
        return {
          side: o?.side ?? "buy",
          price: f.price,
          qty: f.qty,
          fee_usd: f.fee_usd,
        };
      });
  for (const f of fillRows) {
    const signed = f.side === "sell" ? 1 : -1;
    equity += signed * Number(f.price) * Number(f.qty) - Number(f.fee_usd ?? 0);
  }
  const symbols = ["BTCUSDT", "ETHUSDT"];
  return c.json({
    lane: "CRYPTO",
    symbols,
    streams: symbols.map((s) => `${s.toLowerCase()}@trade`),
    equity_usd: equity,
    positions,
    fills: fillRows,
    generated_at: new Date().toISOString(),
  });
});

app.get("/api/exec", async (c) => {
  const db = supabase(c.env);
  const todayStart = new Date();
  todayStart.setUTCHours(0, 0, 0, 0);
  const [{ data: controls }, { data: positions }, { data: orders }, { data: fills }] =
    await Promise.all([
      db.from("exec_controls").select("*").order("strategy"),
      db.from("exec_positions").select("*").order("updated_at", { ascending: false }),
      db.from("exec_orders").select("*").order("created_at", { ascending: false }).limit(50),
      db
        .from("exec_fills")
        .select("id,order_id,price,qty,fee_usd,mode,created_at")
        .gte("created_at", todayStart.toISOString())
        .limit(200),
    ]);

  const orderById = new Map((orders ?? []).map((o) => [o.id, o]));
  const pnlByStrategy: Record<string, number> = {};
  for (const f of fills ?? []) {
    const o = orderById.get(f.order_id);
    if (!o) continue;
    const signed = o.side === "sell" ? 1 : -1;
    const pnl = signed * Number(f.price) * Number(f.qty) - Number(f.fee_usd ?? 0);
    pnlByStrategy[o.strategy] = (pnlByStrategy[o.strategy] ?? 0) + pnl;
  }

  const byLane: Record<string, { mode: string; halted: boolean; today_pnl: number; loss_limit: number; strategy: string }[]> =
    { PRED: [], CRYPTO: [], CHAIN: [] };
  for (const ctrl of controls ?? []) {
    const lane = String(ctrl.lane || "CRYPTO");
    const entry = {
      strategy: String(ctrl.strategy),
      mode: String(ctrl.mode),
      halted: Boolean(ctrl.halted),
      today_pnl: pnlByStrategy[ctrl.strategy] ?? 0,
      loss_limit: Number(ctrl.daily_loss_limit_usd),
    };
    if (lane in byLane) byLane[lane].push(entry);
    else byLane.CRYPTO.push(entry);
  }

  return c.json({
    generated_at: new Date().toISOString(),
    controls: controls ?? [],
    positions: positions ?? [],
    orders: orders ?? [],
    today_pnl_by_strategy: pnlByStrategy,
    by_lane: byLane,
  });
});

app.post("/api/controls", async (c) => {
  if (!requireFillToken(c)) return c.json({ error: "Unauthorized" }, 401);
  const body = await c.req
    .json<{
      action?: string;
      strategy?: string;
      mode?: string;
    }>()
    .catch(() => ({} as { action?: string; strategy?: string; mode?: string }));
  const action = body.action;
  const db = supabase(c.env);

  if (action === "kill") {
    const { error } = await db
      .from("exec_controls")
      .update({ halted: true, halt_reason: "kill", updated_at: new Date().toISOString() })
      .neq("strategy", "");
    if (error) return c.json({ error: error.message }, 500);
    return c.json({ ok: true, action: "kill" });
  }

  if (!body.strategy) return c.json({ error: "strategy required" }, 400);

  if (action === "pause") {
    const { error } = await db
      .from("exec_controls")
      .update({
        halted: true,
        halt_reason: "pause",
        updated_at: new Date().toISOString(),
      })
      .eq("strategy", body.strategy);
    if (error) return c.json({ error: error.message }, 500);
    return c.json({ ok: true, action: "pause", strategy: body.strategy });
  }

  if (action === "resume") {
    const { error } = await db
      .from("exec_controls")
      .update({ halted: false, halt_reason: "", updated_at: new Date().toISOString() })
      .eq("strategy", body.strategy);
    if (error) return c.json({ error: error.message }, 500);
    return c.json({ ok: true, action: "resume", strategy: body.strategy });
  }

  if (action === "mode") {
    const mode = body.mode === "off" || body.mode === "paper" ? body.mode : null;
    if (!mode) return c.json({ error: "mode must be off|paper (live via CLI only)" }, 400);
    const { error } = await db
      .from("exec_controls")
      .update({ mode, updated_at: new Date().toISOString() })
      .eq("strategy", body.strategy);
    if (error) return c.json({ error: error.message }, 500);
    return c.json({ ok: true, action: "mode", strategy: body.strategy, mode });
  }

  return c.json({ error: "unknown action" }, 400);
});

app.get("/api/status", async (c) => {
  const db = supabase(c.env);
  const today = new Date().toISOString().slice(0, 10);
  const [jobs, candCount, forecastCount, llm] = await Promise.all([
    db
      .from("job_runs")
      .select("id,job_name,status,started_at,finished_at,detail,error")
      .order("started_at", { ascending: false })
      .limit(8),
    db.from("candidates").select("*", { count: "exact", head: true }),
    db.from("forecasts").select("*", { count: "exact", head: true }),
    db.from("llm_usage").select("*").eq("usage_date", today).maybeSingle(),
  ]);
  const lastScan = (jobs.data ?? []).find((j) => j.job_name === "scan") ?? null;
  return c.json({
    generated_at: new Date().toISOString(),
    candidates: candCount.count ?? 0,
    forecasts: forecastCount.count ?? 0,
    llm_today: llm.data ?? { usage_date: today, cost_usd: 0, calls: 0 },
    last_scan: lastScan,
    jobs: jobs.data ?? [],
    error: jobs.error?.message ?? candCount.error?.message ?? null,
  });
});

app.get("/api/journal", async (c) => {
  const db = supabase(c.env);
  const [{ data: decisions }, { data: trades }] = await Promise.all([
    db.from("decisions").select("*").order("created_at", { ascending: false }).limit(40),
    db.from("trades").select("*").order("created_at", { ascending: false }).limit(40),
  ]);
  return c.json({ decisions: decisions ?? [], trades: trades ?? [] });
});

app.get("/api/calibration", async (c) => {
  const db = supabase(c.env);
  const { data } = await db.from("outcomes").select("brier_ai,brier_market,outcome,created_at,market_id");
  const rows = data ?? [];
  const n = rows.length;
  const avgAi = n ? rows.reduce((s, r) => s + Number(r.brier_ai), 0) / n : null;
  const avgM = n ? rows.reduce((s, r) => s + Number(r.brier_market), 0) / n : null;
  return c.json({
    n,
    mean_brier_ai: avgAi,
    mean_brier_market: avgM,
    ai_beats_market: avgAi != null && avgM != null ? avgAi < avgM : null,
    rows,
  });
});

app.get("/api/llm", async (c) => {
  const db = supabase(c.env);
  const { data } = await db.from("llm_usage").select("*").order("usage_date", { ascending: false }).limit(30);
  return c.json({ rows: data ?? [] });
});

app.post("/api/decisions/:id", async (c) => {
  if (!requireFillToken(c)) return c.json({ error: "Unauthorized" }, 401);
  const id = Number(c.req.param("id"));
  const body = await c.req.json<{ action?: string }>().catch(() => ({} as { action?: string }));
  const action = body.action === "take" || body.action === "skip" ? body.action : null;
  if (!action || !Number.isFinite(id)) return c.json({ error: "Invalid action or id" }, 400);
  const db = supabase(c.env);
  const { error } = await db
    .from("decisions")
    .update({ action, source: "board", updated_at: new Date().toISOString() })
    .eq("id", id);
  if (error) return c.json({ error: error.message }, 500);
  return c.json({ ok: true, id, action });
});

app.post("/fills", async (c) => {
  const contentType = c.req.header("content-type") || "";
  let payload: Record<string, unknown>;
  if (contentType.includes("application/json")) {
    payload = await c.req.json();
  } else {
    const body = await c.req.parseBody();
    payload = body as Record<string, unknown>;
  }
  const token = String(payload.token ?? c.req.header("x-fathom-token") ?? "");
  if (!c.env.FILL_FORM_TOKEN || token !== c.env.FILL_FORM_TOKEN) {
    return c.json({ error: "Unauthorized" }, 401);
  }
  const price = Number(payload.price);
  const qty = Number(payload.qty);
  const fee = Number(payload.fee_usd ?? 0);
  const notional = price * qty;
  const db = supabase(c.env);
  const { error } = await db.from("trades").insert({
    decision_id: payload.decision_id ? Number(payload.decision_id) : null,
    forecast_id: payload.forecast_id ? Number(payload.forecast_id) : null,
    venue: String(payload.venue),
    market_id: String(payload.market_id),
    side: String(payload.side),
    price,
    qty,
    notional_usd: notional,
    fee_usd: fee,
    settled: false,
    strategy: "polymarket_prob",
    strategy_version: "v0.1.0",
  });
  if (error) return c.json({ error: error.message }, 500);
  return c.json({ ok: true });
});

async function telegramReply(env: Env, chatId: number, text: string) {
  if (!env.TELEGRAM_BOT_TOKEN) return;
  await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/sendMessage`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ chat_id: chatId, text, parse_mode: "HTML" }),
  });
}

app.post("/telegram/webhook", async (c) => {
  const header = c.req.header("X-Telegram-Bot-Api-Secret-Token");
  if (!verifyTelegramSecret(header, c.env.TELEGRAM_WEBHOOK_SECRET)) {
    return c.text("forbidden", 403);
  }
  const update = await c.req.json<{
    callback_query?: { id: string; data?: string; message?: { chat: { id: number }; message_id: number } };
    message?: { text?: string; chat: { id: number } };
  }>();

  const db = supabase(c.env);

  const textCmd = parseExecTextCommand(update.message?.text);
  if (textCmd && update.message) {
    const chatId = update.message.chat.id;
    if (textCmd.type === "status") {
      const { data: controls } = await db.from("exec_controls").select("*");
      const lines = (controls ?? []).map(
        (r) =>
          `${r.strategy} lane=${r.lane} mode=${r.mode} halted=${r.halted}${r.halt_reason ? `(${r.halt_reason})` : ""}`,
      );
      await telegramReply(c.env, chatId, lines.length ? lines.join("\n") : "no exec_controls");
      return c.json({ ok: true });
    }
    if (textCmd.type === "kill") {
      await db
        .from("exec_controls")
        .update({ halted: true, halt_reason: "kill", updated_at: new Date().toISOString() })
        .neq("strategy", "");
      await telegramReply(c.env, chatId, "KILL: all strategies halted");
      return c.json({ ok: true });
    }
    if (textCmd.type === "pause") {
      await db
        .from("exec_controls")
        .update({
          halted: true,
          halt_reason: "pause",
          updated_at: new Date().toISOString(),
        })
        .eq("strategy", textCmd.strategy);
      await telegramReply(c.env, chatId, `paused ${textCmd.strategy}`);
      return c.json({ ok: true });
    }
    if (textCmd.type === "resume") {
      await db
        .from("exec_controls")
        .update({ halted: false, halt_reason: "", updated_at: new Date().toISOString() })
        .eq("strategy", textCmd.strategy);
      await telegramReply(c.env, chatId, `resumed ${textCmd.strategy}`);
      return c.json({ ok: true });
    }
  }

  const cb = update.callback_query;
  if (!cb?.data) return c.json({ ok: true });
  const parsed = parseCallbackData(cb.data);
  if (!parsed) return c.json({ ok: true });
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
