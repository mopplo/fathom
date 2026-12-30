import { Hono } from "hono";
import {
  clearOverviewCache,
  isCachedRead,
  overviewCacheKey,
  overviewResponse,
  readOverviewCache,
  writeOverviewCache,
} from "./overviewCache";
import type { Env } from "./env";
import { supabase } from "./db";
import { loadPredMarks, revaluePredPortfolio } from "./marks";
import { CONSERVATIVE_POLYMARKET_RATE, polymarketFee, polymarketFeeRate } from "./fees";
import {
  cryptoPaperStats,
  evaluateCryptoPaper,
  cumulativeInvested,
  fetchAllRows,
  normalizeCategory,
  type PaperEvaluation,
} from "./returns";
import {
  backtestEdgeOk,
  buildDeskAlerts,
  buildEvidence,
  collapseRecentOrders,
  calibrationArm,
  dedupeOutcomes,
  evidenceRows,
  shadowReturns,
  computePredCalibration,
  groupCalibrationByVersion,
  buildTrendStatus,
  enrichOpenPositions,
  hoursToEnd,
  laneForVenue,
  lastActivityByStrategy,
  liveEdge,
  parseClobTokenIds,
  summarizeChainSignals,
  summarizeStrategyEquity,
} from "./board";
import {
  isAllowedChat,
  parseCallbackData,
  parseExecTextCommand,
  verifyTelegramSecret,
} from "./telegram";

const app = new Hono<{ Bindings: Env }>();

app.use("/api/*", async (c, next) => {
  if (c.req.method !== "GET" || !isCachedRead(c.req.url)) return next();
  const key = overviewCacheKey(c.req.url);
  const cached = await readOverviewCache(key);
  if (cached) return overviewResponse(cached, true);
  await next();
  if (c.res.status === 200) {
    const body = await c.res.clone().text();
    const write = writeOverviewCache(key, body);
    try {
      c.executionCtx.waitUntil(write);
    } catch {
      await write;
    }
    c.res.headers.set("X-Fathom-Cache", "MISS");
    c.res.headers.set("Cache-Control", "no-store");
  }
});

app.use("*", async (c, next) => {
  await next();
  if (c.req.method !== "GET" && c.req.method !== "HEAD" && c.res.status < 400) {
    await clearOverviewCache(c.req.url);
  }
});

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
  const { data: recentCandidates, error: cErr } = await db
    .from("candidates")
    .select(
      "id,venue,market_id,question,yes_price,liquidity,volume_24h,spread,hours_to_end,category,created_at",
    )
    .eq("venue", "polymarket")
    .order("created_at", { ascending: false })
    .limit(500);
  const uniqueCandidates = new Map<string, NonNullable<typeof recentCandidates>[number]>();
  for (const row of recentCandidates ?? []) {
    const key = `${row.venue}:${row.market_id}`;
    if (!uniqueCandidates.has(key)) uniqueCandidates.set(key, row);
  }
  const candidates = [...uniqueCandidates.values()].slice(0, 80);
  const ids = candidates.map((row) => String(row.market_id));
  const [forecastRes, decisionRes, marketRes] = ids.length
    ? await Promise.all([
        db
          .from("forecasts")
          .select(
            "id,candidate_id,venue,market_id,p,m,confidence,prompt_version,model,created_at",
          )
          .eq("venue", "polymarket")
          .in("market_id", ids)
          .order("created_at", { ascending: false })
          .limit(1000),
        db
          .from("decisions")
          .select("id,forecast_id,venue,market_id,action,suggested_size_usd,risk_allow,risk_reason,updated_at")
          .eq("venue", "polymarket")
          .in("market_id", ids)
          .order("updated_at", { ascending: false })
          .limit(1000),
        db
          .from("markets")
          .select("venue,market_id,end_time,category,clobTokenIds:raw->clobTokenIds")
          .eq("venue", "polymarket")
          .in("market_id", ids),
      ])
    : [null, null, null];
  const forecasts = forecastRes?.data ?? [];
  const decisions = decisionRes?.data ?? [];
  const markets = marketRes?.data ?? [];

  if (cErr) return c.json({ error: cErr.message, items: [] }, 500);

  const marketById = new Map((markets ?? []).map((m) => [`${m.venue}:${m.market_id}`, m]));
  const forecastByMarket = new Map<string, (typeof forecasts)[number]>();
  const rank = (version: string | null | undefined): number => {
    const v = String(version ?? "");
    if (v === ACTIVE_PRED_PROMPT_VERSION) return 0;
    if (v === `${ACTIVE_PRED_PROMPT_VERSION}-nonews`) return 1;
    if (v.startsWith("v") && !v.includes("-blind")) return 2;
    if (v.includes("-blind")) return 3;
    return 4;
  };
  for (const f of forecasts) {
    const key = `${f.venue}:${f.market_id}`;
    const current = forecastByMarket.get(key);
    if (!current || rank(f.prompt_version) < rank(current.prompt_version)) {
      forecastByMarket.set(key, f);
    }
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
    const tokenIds = parseClobTokenIds({ clobTokenIds: market?.clobTokenIds });
    const end = market?.end_time as string | undefined;
    const ttl = row.hours_to_end ?? hoursToEnd(end);
    const p = forecast?.p ?? null;
    const m = forecast?.m ?? row.yes_price ?? null;
    return {
      lane: laneForVenue(row.venue),
      tag: normalizeCategory(market?.category || row.category),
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
            rationale: "",
            counterargument: "",
            confidence: forecast.confidence,
            prompt_version: forecast.prompt_version ?? null,
            model: forecast.model ?? null,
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
  const [
    { data: controls },
    { data: execPositions },
    { data: paperPositions },
    { data: fills },
    { data: execFills },
    { data: snapshots },
  ] = await Promise.all([
    db.from("exec_controls").select("*").eq("lane", "CRYPTO"),
    db.from("exec_positions").select("*").eq("lane", "CRYPTO"),
    db.from("paper_positions").select("*"),
    db.from("paper_fills").select("*").order("created_at", { ascending: false }).limit(50),
    db
      .from("exec_fills")
      .select("*, exec_orders(side,symbol_or_market,lane,strategy,mode)")
      .order("created_at", { ascending: false })
      .limit(50),
    recentSnapshots(db, 500),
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
  const fillRows = (fills ?? []).length
    ? fills ?? []
    : (execFills ?? []).map((f) => {
        const o = f.exec_orders as { side?: string } | null;
        return {
          side: String(f.side || o?.side || "buy"),
          price: f.price,
          qty: f.qty,
          fee_usd: f.fee_usd,
        };
      });
  const todayStart = new Date();
  todayStart.setUTCHours(0, 0, 0, 0);
  const { summaryByStrategy } = summarizeStrategyEquity({
    controls: controls ?? [],
    snapshots: snapshots ?? [],
    positions: execPositions ?? [],
    dayIso: todayStart.toISOString(),
  });
  const equity = Object.values(summaryByStrategy).reduce((sum, s) => sum + s.equity_usd, 0);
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

function ageMinutes(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const t = Date.parse(iso);
  if (!Number.isFinite(t)) return null;
  return (Date.now() - t) / 60_000;
}

function jobHealth(
  status: string | null | undefined,
  minutes: number | null,
  staleAfterMin: number,
): "ok" | "warn" | "bad" | "off" {
  if (minutes == null) return "off";
  if (status === "error") return "bad";
  if (minutes > staleAfterMin) return "warn";
  if (status === "ok" || status === "running") return "ok";
  return "warn";
}

type JobRunRow = {
  id: number;
  job_name: string;
  status: string;
  started_at: string;
  finished_at: string | null;
  detail: unknown;
  error: string | null;
};

async function latestJob(
  db: ReturnType<typeof supabase>,
  jobName: string,
): Promise<JobRunRow | null> {
  const { data } = await db
    .from("job_runs")
    .select("id,job_name,status,started_at,finished_at,detail,error")
    .eq("job_name", jobName)
    .order("started_at", { ascending: false })
    .limit(1);
  return (data?.[0] as JobRunRow | undefined) ?? null;
}

/** Newest `limit` equity snapshots, returned oldest-first for charting. */
async function recentSnapshots(
  db: ReturnType<typeof supabase>,
  limit: number,
  strategy?: string,
): Promise<{ data: Record<string, unknown>[]; error: string | null }> {
  let query = db
    .from("equity_snapshots")
    .select("strategy,ts,cash,mtm_value,realized,unrealized")
    .order("ts", { ascending: false })
    .limit(limit);
  if (strategy) query = query.eq("strategy", strategy);
  const { data, error } = await query;
  return { data: [...(data ?? [])].reverse(), error: error?.message ?? null };
}

async function fetchChainReturns(
  db: ReturnType<typeof supabase>,
  sinceIso: string,
): Promise<Record<string, unknown>[]> {
  const pageSize = 1000;
  const maxRows = 20_000;
  const page = async (from: number, withCount = false) => {
    const query = withCount
      ? db
          .from("chain_signals")
          .select("id,kind,chain_id,pair_address,created_at,ret_1h,ret_4h,ret_24h", {
            count: "exact",
          })
      : db
          .from("chain_signals")
          .select("id,kind,chain_id,pair_address,created_at,ret_1h,ret_4h,ret_24h");
    return await query
      .gte("created_at", sinceIso)
      .order("id", { ascending: false })
      .range(from, from + pageSize - 1);
  };
  const first = await page(0, true);
  if (first.error || !first.data) return [];
  const rows: Record<string, unknown>[] = [...first.data];
  if (first.data.length < pageSize) return rows;

  if (first.count != null) {
    const offsets: number[] = [];
    for (let from = pageSize; from < Math.min(first.count, maxRows); from += pageSize) {
      offsets.push(from);
    }
    const pages = await Promise.all(offsets.map((from) => page(from)));
    for (const result of pages) {
      if (result.error || !result.data) break;
      rows.push(...result.data);
    }
    return rows;
  }
  for (let from = pageSize; from < maxRows; from += pageSize) {
    const result = await page(from);
    if (result.error || !result.data) break;
    rows.push(...result.data);
    if (result.data.length < pageSize) break;
  }
  return rows;
}

/** Keep in step with PRED_PROMPT_VERSION / PRED_PROMPT_VARIANT on the Fly runner. */
const ACTIVE_PRED_PROMPT_VERSION = "v0.3.0";

async function fetchMarketCategories(
  db: ReturnType<typeof supabase>,
  ids: string[],
): Promise<Map<string, string>> {
  const out = new Map<string, string>();
  const chunk = 80;
  const parts: string[][] = [];
  for (let i = 0; i < ids.length; i += chunk) parts.push(ids.slice(i, i + chunk));
  const results = await Promise.all(
    parts.map((part) => db.from("markets").select("market_id,category").in("market_id", part)),
  );
  for (const { data } of results) {
    for (const m of data ?? []) {
      if (m.category) out.set(String(m.market_id), normalizeCategory(m.category) ?? "other");
    }
  }
  return out;
}

async function fetchBinancePrices(symbols: string[]): Promise<Map<string, number>> {
  const out = new Map<string, number>();
  if (!symbols.length) return out;
  try {
    const res = await fetch(
      `https://data-api.binance.vision/api/v3/ticker/price?symbols=${encodeURIComponent(
        JSON.stringify(symbols),
      )}`,
    );
    if (!res.ok) return out;
    const data = (await res.json()) as { symbol: string; price: string }[];
    for (const row of data) {
      const px = Number(row.price);
      if (Number.isFinite(px) && px > 0) out.set(row.symbol, px);
    }
  } catch {
    // Fall back to cost basis when Binance is unreachable from the edge.
  }
  return out;
}

async function fetchBuyHoldReturn(symbols: string[], start: number): Promise<number | null> {
  if (!symbols.length) return null;
  try {
    const current = await fetchBinancePrices(symbols);
    const returns = await Promise.all(
      symbols.map(async (symbol) => {
        const res = await fetch(
          `https://data-api.binance.vision/api/v3/klines?symbol=${encodeURIComponent(symbol)}&interval=1h&startTime=${Math.floor(start)}&limit=1`,
        );
        if (!res.ok) throw new Error("benchmark unavailable");
        const data = (await res.json()) as unknown[][];
        const initial = Number(data[0]?.[1]);
        const last = current.get(symbol);
        if (!(initial > 0) || last == null) throw new Error("benchmark unavailable");
        return last / initial - 1;
      }),
    );
    return returns.reduce((a, b) => a + b, 0) / returns.length;
  } catch {
    return null;
  }
}

app.get("/api/overview", async (c) => {
  const db = supabase(c.env);
  const todayStart = new Date();
  todayStart.setUTCHours(0, 0, 0, 0);
  const dayIso = todayStart.toISOString();
  const sevenDaysIso = new Date(Date.now() - 7 * 86_400_000).toISOString();

  // Start independent ledger queries alongside the first batch.
  const buyFillsPromise = fetchAllRows(
    db,
    "exec_fills",
    "id,order_id,price,qty,fee_usd,mode,strategy,side,symbol_or_market,created_at,exec_orders(strategy,side,symbol_or_market)",
  );
  const epochPromise = Promise.resolve(db.from("exec_paper_epochs").select("*"));
  const dailyRunPromise = Promise.resolve(
    db
      .from("exec_daily_runs")
      .select("strategy,mode,day,status,finished_at,detail")
      .eq("strategy", "crypto_tsmom_daily")
      .eq("mode", "paper")
      .order("day", { ascending: false })
      .limit(1),
  );
  const btcKlinePromise = Promise.resolve(
    db
      .from("kline_history")
      .select("open_time,close")
      .eq("instrument", "BTCUSDT")
      .eq("interval", "1h")
      .order("open_time", { ascending: false })
      .limit(800),
  );
  const gatePromise = Promise.resolve(
    db.from("exec_live_gates").select("strategy,result,updated_at"),
  );
  // Avoid unhandled rejections if an earlier query fails; each promise is awaited below.
  for (const pending of [buyFillsPromise, epochPromise, gatePromise, dailyRunPromise, btcKlinePromise]) {
    pending.catch(() => undefined);
  }

  const [
    lastScan,
    lastExecPaper,
    lastExecLive,
    lastCexPaper,
    lastSettle,
    lastChain,
    { count: candidatesToday },
    { count: forecastsToday },
    { count: ordersToday },
    { count: fillsToday },
    { count: chainSignalsToday },
    { count: candidatesAll },
    { count: forecastsAll },
    { data: outcomes },
    { data: recentOrdersRaw },
    { data: controls },
    { data: positions },
    { data: snapshots },
    { data: markets },
    { data: recentCandidates },
    { data: recentForecasts },
    { data: backtestRuns },
    chainSignals7d,
    { data: activityOrders },
    { data: latestForecast },
  ] = await Promise.all([
    // Per-name latest — exec ticks every ~1m and would drown scan/settle in a global LIMIT 40.
    latestJob(db, "scan"),
    latestJob(db, "exec_paper"),
    latestJob(db, "exec_live"),
    latestJob(db, "cex_paper"),
    latestJob(db, "settle"),
    latestJob(db, "chain_scan"),
    db.from("candidates").select("*", { count: "exact", head: true }).gte("created_at", dayIso),
    db.from("forecasts").select("*", { count: "exact", head: true }).gte("created_at", dayIso),
    db.from("exec_orders").select("*", { count: "exact", head: true }).gte("created_at", dayIso),
    db.from("exec_fills").select("*", { count: "exact", head: true }).gte("created_at", dayIso),
    db.from("chain_signals").select("*", { count: "exact", head: true }).gte("created_at", dayIso),
    db.from("candidates").select("*", { count: "exact", head: true }),
    db.from("forecasts").select("*", { count: "exact", head: true }),
    fetchAllRows(
      db,
      "outcomes",
      "id,forecast_id,market_id,outcome,brier_ai,brier_market,created_at,forecasts(id,p,m,created_at,prompt_version,model,fee_rate,market_snapshots(spread),candidates(spread))",
    ),
    db
      .from("exec_orders")
      .select(
        "id,strategy,lane,symbol_or_market,side,qty,limit_price,status,reject_reason,created_at,data_flag," +
          "signal_p:signal_json->p,signal_m:signal_json->m,signal_question:signal_json->>question," +
          "signal_reset:signal_json->paper_reset",
      )
      .order("created_at", { ascending: false })
      .limit(40),
    db.from("exec_controls").select("*").order("strategy"),
    db.from("exec_positions").select("*").order("updated_at", { ascending: false }),
    recentSnapshots(db, 1500),
    db.from("markets").select("market_id,question,category,feesEnabled:raw->feesEnabled,feeSchedule:raw->feeSchedule").limit(600),
    db
      .from("candidates")
      .select("market_id,question,yes_price,category,created_at")
      .eq("venue", "polymarket")
      .order("created_at", { ascending: false })
      .limit(120),
    db
      .from("forecasts")
      .select("market_id,p,m,confidence,created_at")
      .eq("prompt_version", ACTIVE_PRED_PROMPT_VERSION)
      .order("created_at", { ascending: false })
      .limit(120),
    db
      .from("backtest_runs")
      .select("id,strategy,strategy_version,params,started_at,finished_at,report,created_at")
      .order("id", { ascending: false })
      .limit(30),
    fetchChainReturns(db, sevenDaysIso),
    db
      .from("exec_orders")
      .select("strategy,created_at")
      .gte("created_at", sevenDaysIso)
      .order("created_at", { ascending: false })
      .limit(2000),
    db.from("forecasts").select("created_at").order("created_at", { ascending: false }).limit(1),
  ]);

  const lastExec = lastExecLive ?? lastExecPaper ?? lastCexPaper;
  const lastActivity = lastActivityByStrategy(
    activityOrders ?? [],
    latestForecast?.[0]?.created_at ? String(latestForecast[0].created_at) : null,
  );

  const scanMin = ageMinutes(lastScan?.finished_at || lastScan?.started_at);
  const execMin = ageMinutes(lastExec?.finished_at || lastExec?.started_at);
  const settleMin = ageMinutes(lastSettle?.finished_at || lastSettle?.started_at);
  const chainMin = ageMinutes(lastChain?.finished_at || lastChain?.started_at);

  const scanDetail = (lastScan?.detail || {}) as Record<string, unknown>;
  const candToday = candidatesToday ?? 0;
  const fcstToday = forecastsToday ?? 0;
  const emptyReasons: Record<string, string> = {
    PRED:
      candToday === 0 && (candidatesAll ?? 0) === 0 && !lastScan
        ? "No scan has run yet — enable GitHub Action scan or run fathom-scan"
        : candToday === 0
          ? `0 candidates today${
              lastScan ? ` · last scan ${scanMin?.toFixed(0) ?? "?"}m ago` : ""
            }${
              scanDetail.reject_price_band != null
                ? ` (reject_price_band ${String(scanDetail.reject_price_band)})`
                : ""
            }`
          : fcstToday === 0
            ? `Have ${candToday} candidates today but 0 forecasts (LLM budget or errors)`
            : "PRED has data — open the lane",
    CRYPTO: "CRYPTO waits for closed-bar trend cross on BTC/ETH",
    CHAIN: !lastChain
      ? "No chain_scan yet — Fly loop with --with-chain or run fathom-chain-scan"
      : (chainSignalsToday ?? 0) === 0
        ? `Last chain_scan ${chainMin?.toFixed(0) ?? "?"}m ago; 0 signals today`
        : "CHAIN has signals — open the lane",
  };

  const marketQuestions = new Map<string, string>();
  const marketCategory = new Map<string, string>();
  const marketFeeRates = new Map<string, number>();
  for (const m of markets ?? []) {
    const mid = String(m.market_id ?? "");
    if (!mid) continue;
    const feeRate = polymarketFeeRate(m);
    if (feeRate != null) marketFeeRates.set(mid, feeRate);
    if (m.question) marketQuestions.set(mid, String(m.question));
    if (m.category) marketCategory.set(mid, normalizeCategory(m.category) ?? "other");
  }
  const predYesPrices = new Map<string, number>();
  for (const cand of recentCandidates ?? []) {
    const mid = String(cand.market_id ?? "");
    if (!mid) continue;
    if (cand.question && !marketQuestions.has(mid)) {
      marketQuestions.set(mid, String(cand.question));
    }
    if (cand.category && !marketCategory.has(mid)) {
      marketCategory.set(mid, normalizeCategory(cand.category) ?? "other");
    }
    if (!predYesPrices.has(mid) && cand.yes_price != null) {
      predYesPrices.set(mid, Number(cand.yes_price));
    }
  }

  // These queries depend only on the first batch, so run them concurrently.
  const earlyOpen = (positions ?? []).filter((p) => Number(p.qty ?? 0) > 0);
  const earlyPredIds = [
    ...new Set(
      earlyOpen.filter((p) => String(p.lane) === "PRED").map((p) => String(p.symbol_or_market)),
    ),
  ];
  const earlyCryptoSymbols = [
    ...new Set(
      earlyOpen
        .filter((p) => String(p.lane) === "CRYPTO")
        .map((p) => String(p.symbol_or_market)),
    ),
  ];
  const earlySettledIds = [
    ...new Set((outcomes ?? []).map((r) => String(r.market_id ?? "")).filter(Boolean)),
  ];
  const categoriesPromise = fetchMarketCategories(db, earlySettledIds);
  const predMarksPromise = loadPredMarks(db, positions ?? []);
  const cryptoMarksPromise = fetchBinancePrices(earlyCryptoSymbols);
  const openPredCandsPromise = earlyPredIds.length
    ? Promise.resolve(
        db
          .from("candidates")
          .select("market_id,question,yes_price,created_at")
          .in("market_id", earlyPredIds)
          .order("created_at", { ascending: false })
          .limit(200),
      )
    : Promise.resolve({ data: [] as Record<string, unknown>[] });
  const positionOrdersPromise = Promise.all(
    earlyOpen.map(async (p) => {
      const { data } = await db
        .from("exec_orders")
        .select("id,strategy,symbol_or_market,mode,side,status,reject_reason,created_at")
        .eq("strategy", p.strategy)
        .eq("symbol_or_market", p.symbol_or_market)
        .eq("mode", p.mode)
        .order("created_at", { ascending: false })
        .limit(1);
      return (data ?? []) as Array<Record<string, unknown>>;
    }),
  );
  const firstEquityPromise = new Map<string, PromiseLike<any>>(
    (controls ?? [])
      .filter((ctrl) => String(ctrl.lane || "CRYPTO") === "CRYPTO")
      .map((ctrl) => [
        String(ctrl.strategy),
        Promise.resolve(
          db
            .from("equity_snapshots")
            .select("ts")
            .eq("strategy", String(ctrl.strategy))
            .eq("mode", "paper")
            .order("ts", { ascending: true })
            .limit(1),
        ),
      ]),
  );
  for (const pending of [
    categoriesPromise,
    predMarksPromise,
    cryptoMarksPromise,
    openPredCandsPromise,
    positionOrdersPromise,
    ...firstEquityPromise.values(),
  ]) {
    Promise.resolve(pending).catch(() => undefined);
  }

  // Categories come from `markets` for every settled market, not just the first 600 listed.
  const settledCategory = await categoriesPromise;
  const calibrationGroups = groupCalibrationByVersion(outcomes ?? []);
  // Same selection as the Python gate: the active prompt version, newest model.
  const activeGroup = calibrationGroups.find((g) => g.prompt_version === ACTIVE_PRED_PROMPT_VERSION);
  const outcomeRows = dedupeOutcomes<Record<string, any>>(outcomes ?? [])
    .filter((r) => {
      const fc = Array.isArray(r.forecasts) ? r.forecasts[0] : r.forecasts;
      return (
        activeGroup != null &&
        calibrationArm(fc ?? null).version === activeGroup.prompt_version &&
        calibrationArm(fc ?? null).model === activeGroup.model
      );
    })
    .map((r) => ({
      market_id: r.market_id,
      forecast_id: r.forecast_id,
      outcome: r.outcome,
      forecasts: r.forecasts,
      created_at: r.created_at,
      brier_ai: r.brier_ai,
      brier_market: r.brier_market,
      category:
        settledCategory.get(String(r.market_id ?? "")) ??
        marketCategory.get(String(r.market_id ?? "")) ??
        "",
    }));
  const predCal = computePredCalibration(outcomeRows);

  // Calibrated actionable PRED opportunities (positive net edge after 1.5% cost only)
  const latestFcst = new Map<string, { p: number; m: number; confidence: number }>();
  for (const f of recentForecasts ?? []) {
    const mid = String(f.market_id ?? "");
    if (mid && !latestFcst.has(mid)) {
      latestFcst.set(mid, {
        p: Number(f.p),
        m: Number(f.m),
        confidence: Number(f.confidence ?? 0),
      });
    }
  }
  const topPositivePred: Array<{
    market_id: string;
    question: string;
    side: "YES" | "NO";
    p_raw: number;
    p_cal: number;
    m: number;
    net_edge: number;
  }> = [];
  const seenCandMarket = new Set<string>();
  for (const cand of recentCandidates ?? []) {
    const mid = String(cand.market_id ?? "");
    if (!mid || seenCandMarket.has(mid)) continue;
    seenCandMarket.add(mid);
    const fc = latestFcst.get(mid);
    if (!fc) continue;
    const m = Number(cand.yes_price ?? fc.m);
    const cat = String(cand.category || marketCategory.get(mid) || "").trim().toLowerCase();
    const catBucket = cat ? predCal.by_category[cat] : undefined;
    const bucket = catBucket && catBucket.status !== "cold_start" ? catBucket : predCal;
    const weight = predCal.shrinkage_w > 0 ? bucket.shrinkage_w : 0;
    if (weight <= 0) continue;
    const pCal = m + weight * (fc.p - m);
    const price = pCal >= m ? m : 1 - m;
    const rate = marketFeeRates.get(mid) ?? CONSERVATIVE_POLYMARKET_RATE;
    const netEdge = Math.abs(pCal - m) - polymarketFee(1, price, rate);
    if (netEdge > 0) {
      topPositivePred.push({
        market_id: mid,
        question: String(cand.question || marketQuestions.get(mid) || mid),
        side: pCal >= m ? "YES" : "NO",
        p_raw: fc.p,
        p_cal: pCal,
        m,
        net_edge: netEdge,
      });
    }
  }
  topPositivePred.sort((a, b) => b.net_edge - a.net_edge);

  // Portfolio & equity curves
  const { equityByStrategy, summaryByStrategy } = summarizeStrategyEquity({
    controls: controls ?? [],
    snapshots: snapshots ?? [],
    positions: positions ?? [],
    dayIso,
  });
  const predMarks = await predMarksPromise;
  revaluePredPortfolio(summaryByStrategy, positions ?? [], predMarks);
  const strategyList = Object.values(summaryByStrategy);
  const totalPortfolio = strategyList.reduce(
    (acc, s) => ({
      bankroll_usd: acc.bankroll_usd + s.bankroll_usd,
      equity_usd: acc.equity_usd + s.equity_usd,
      realized_usd: acc.realized_usd + s.realized_usd,
      unrealized_usd: acc.unrealized_usd + s.unrealized_usd,
      today_pnl_usd: acc.today_pnl_usd + s.today_pnl_usd,
    }),
    { bankroll_usd: 0, equity_usd: 0, realized_usd: 0, unrealized_usd: 0, today_pnl_usd: 0 },
  );

  // Build combined "ALL" equity series by carrying latest equity per strategy forward
  const latestEqByStrat = new Map<string, number>();
  for (const s of strategyList) {
    latestEqByStrat.set(s.strategy, s.bankroll_usd);
  }
  const allPoints: { t: string; equity: number }[] = [];
  for (const snap of snapshots ?? []) {
    const st = String(snap.strategy ?? "");
    if (!st) continue;
    latestEqByStrat.set(st, Number(snap.cash ?? 0) + Number(snap.mtm_value ?? 0));
    let sumEq = 0;
    for (const v of latestEqByStrat.values()) sumEq += v;
    allPoints.push({ t: String(snap.ts ?? ""), equity: sumEq });
  }
  const equitySeries = { ALL: allPoints, ...equityByStrategy };

  const openRows = (positions ?? []).filter((p) => Number(p.qty ?? 0) > 0);
  const openPredIds = [
    ...new Set(
      openRows.filter((p) => String(p.lane) === "PRED").map((p) => String(p.symbol_or_market)),
    ),
  ];
  const openCryptoSymbols = [
    ...new Set(
      openRows.filter((p) => String(p.lane) === "CRYPTO").map((p) => String(p.symbol_or_market)),
    ),
  ];
  const [cryptoMarks, openPredCands] = await Promise.all([
    cryptoMarksPromise,
    openPredCandsPromise,
  ]);
  const seenOpenPred = new Set<string>();
  for (const cand of openPredCands.data ?? []) {
    const mid = String(cand.market_id ?? "");
    if (!mid || seenOpenPred.has(mid)) continue;
    seenOpenPred.add(mid);
    if (cand.yes_price != null) predYesPrices.set(mid, Number(cand.yes_price));
    if (cand.question && !marketQuestions.has(mid)) marketQuestions.set(mid, String(cand.question));
  }

  for (const id of openPredIds) {
    const mark = predMarks.get(id);
    if (mark) predYesPrices.set(id, mark.price);
    else predYesPrices.delete(id);
  }
  const openPositions = enrichOpenPositions({
    positions: positions ?? [],
    marketQuestions,
    predYesPrices,
    cryptoMarks,
    predMarkTimes: new Map([...predMarks].map(([id, m]) => [id, m.at])),
  });

  // Backtest evidence (with cex_ma <-> cex_ma_paper alias support)
  const latestBacktest = new Map<string, Record<string, unknown>>();
  for (const run of backtestRuns ?? []) {
    const st = String(run.strategy ?? "");
    const segment = (run.params as Record<string, unknown> | null)?.segment;
    if (segment && segment !== "full") continue;
    if (st && !latestBacktest.has(st)) latestBacktest.set(st, run);
  }
  const resolveBacktest = (name: string) =>
    latestBacktest.get(name) ??
    (name === "cex_ma_paper" ? latestBacktest.get("cex_ma") : undefined);

  const cryptoEvidence: Array<{
    strategy: string;
    version: string | null;
    trades: number | null;
    pnl: number | null;
    benchmark_pnl: number | null;
    excess_pnl: number | null;
    max_drawdown: number | null;
    created_at: string | null;
  }> = [];
  for (const ctrl of controls ?? []) {
    if (String(ctrl.lane) !== "CRYPTO") continue;
    const name = String(ctrl.strategy);
    const run = resolveBacktest(name);
    const rep = (run?.report ?? null) as Record<string, unknown> | null;
    cryptoEvidence.push({
      strategy: name,
      version: run ? String(run.strategy_version ?? "") : null,
      trades: rep?.trades != null ? Number(rep.trades) : null,
      pnl: rep?.pnl != null ? Number(rep.pnl) : null,
      benchmark_pnl: rep?.benchmark_pnl != null ? Number(rep.benchmark_pnl) : null,
      excess_pnl: rep?.excess_pnl != null ? Number(rep.excess_pnl) : null,
      max_drawdown: rep?.max_drawdown != null ? Number(rep.max_drawdown) : null,
      created_at: run ? String(run.created_at ?? "") : null,
    });
  }

  const chainEvidence = summarizeChainSignals(chainSignals7d ?? []);

  const heartbeats = {
    scan: {
      status: lastScan?.status ?? null,
      at: lastScan?.finished_at || lastScan?.started_at || null,
      age_min: scanMin,
      health: jobHealth(lastScan?.status, scanMin, 180),
      detail: lastScan?.detail ?? null,
      error: lastScan?.error ?? null,
    },
    exec: {
      status: lastExec?.status ?? null,
      at: lastExec?.finished_at || lastExec?.started_at || null,
      age_min: execMin,
      // Fly ticks each strategy on its cadence (hourly for cex_ma / pred_edge).
      health: jobHealth(lastExec?.status, execMin, 75),
      detail: lastExec?.detail ?? null,
      error: lastExec?.error ?? null,
    },
    settle: {
      status: lastSettle?.status ?? null,
      at: lastSettle?.finished_at || lastSettle?.started_at || null,
      age_min: settleMin,
      health: jobHealth(lastSettle?.status, settleMin, 1440),
      detail: lastSettle?.detail ?? null,
      error: lastSettle?.error ?? null,
    },
    chain: {
      status: lastChain?.status ?? null,
      at: lastChain?.finished_at || lastChain?.started_at || null,
      age_min: chainMin,
      health: jobHealth(lastChain?.status, chainMin, 15),
      detail: lastChain?.detail ?? null,
      error: lastChain?.error ?? null,
    },
  };

  const positionOrders = await positionOrdersPromise;
  const alerts = buildDeskAlerts({
    controls: controls ?? [],
    openPositions,
    predCalibration: predCal,
    heartbeats,
    orders: positionOrders.flat(),
  });

  const [buyFills, epochResult, gateResult, dailyRuns, btcKlines] = await Promise.all([
    buyFillsPromise,
    epochPromise,
    gatePromise,
    dailyRunPromise,
    btcKlinePromise,
  ]);
  const cryptoEvaluations = new Map<string, PaperEvaluation>();
  const gates = new Map<string, Record<string, any>>(
    (gateResult.data ?? []).map((g: Record<string, any>) => [String(g.strategy), g]),
  );
  const epochs = new Map<string, Record<string, any>>(
    (epochResult.data ?? []).map((e: Record<string, any>) => [String(e.strategy), e]),
  );
  await Promise.all(
    (controls ?? [])
      .filter((ctrl) => String(ctrl.lane || "CRYPTO") === "CRYPTO")
      .map(async (ctrl) => {
        const name = String(ctrl.strategy);
        const epoch = epochs.get(name);
        const epochStart = epoch?.started_at ? Date.parse(String(epoch.started_at)) : null;
        const evaluationFills =
          name === "crypto_tsmom_daily"
            ? buyFills.data.filter(
                (f) => epochStart != null && Date.parse(String(f.created_at ?? "")) >= epochStart,
              )
            : buyFills.data;
        const stats = cryptoPaperStats(evaluationFills, name);
        const firstEquity = await firstEquityPromise.get(name);
        const equityTime = Date.parse(String(firstEquity.data?.[0]?.ts ?? ""));
        const times = [stats.first, Number.isFinite(equityTime) ? equityTime : null].filter(
          (t): t is number => t != null,
        );
        const start =
          name === "crypto_tsmom_daily" ? epochStart : times.length ? Math.min(...times) : null;
        const summary = strategyList.find((s) => s.strategy === name);
        const bankroll = Number(summary?.bankroll_usd ?? ctrl.bankroll_usd ?? 0);
        const baseline =
          name === "crypto_tsmom_daily" ? Number(epoch?.baseline_realized_usd ?? 0) : 0;
        const equity = Number(summary?.equity_usd ?? bankroll) - baseline;
        let benchmark: number | null = null;
        if (
          start != null &&
          name !== "cex_ma_paper" &&
          Date.now() - start >= 30 * 86_400_000 &&
          stats.closed >= 5
        ) {
          const symbols = String(ctrl.symbol_whitelist || "BTCUSDT,ETHUSDT")
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean);
          benchmark = await fetchBuyHoldReturn(symbols, start);
        }
        const evaluation = evaluateCryptoPaper({
          strategy: name,
          start,
          closed: stats.closed,
          equity,
          bankroll,
          benchmark,
          gate: gateResult.error ? null : (gates.get(name)?.result ?? null),
          gateUpdatedAt: gates.get(name)?.updated_at ?? null,
        });
        cryptoEvaluations.set(name, evaluation);
      }),
  );

  const promotion = (controls ?? []).map((ctrl) => {
    const name = String(ctrl.strategy);
    const lane = String(ctrl.lane || "CRYPTO");
    const promo = PROMOTION[name] ?? { min_samples: 20, max_drawdown_pct: 25 };
    const run = resolveBacktest(name);
    const rep = (run?.report ?? null) as Record<string, unknown> | null;
    const btTrades = rep?.trades != null ? Number(rep.trades) : 0;
    const samples = lane === "PRED" ? predCal.n : btTrades;
    const maxDdPct = rep?.max_drawdown != null ? Number(rep.max_drawdown) * 100 : null;
    const edgeOk =
      lane === "PRED"
        ? predCal.status === "calibrated" && predCal.shrinkage_w > 0
        : backtestEdgeOk(rep);
    const ddOk = maxDdPct == null || maxDdPct <= promo.max_drawdown_pct;
    const paper = cryptoEvaluations.get(name);
    const stage =
      String(ctrl.mode) === "live"
        ? "LIVE"
        : paper
          ? paper.ready
            ? "READY"
            : "PAPER"
          : samples > 0
            ? "PAPER"
            : "RESEARCH";
    return {
      strategy: name,
      lane,
      mode: String(ctrl.mode || "paper"),
      halted: Boolean(ctrl.halted),
      samples,
      min_samples: promo.min_samples,
      max_drawdown_pct: maxDdPct,
      limit_drawdown_pct: promo.max_drawdown_pct,
      edge_ok: edgeOk,
      stage,
      paper_evaluation: paper ?? null,
      last_activity_at: lastActivity.get(name) ?? null,
    };
  });

  const fillsByOrder = new Map<number, { qty: number; cost: number }>();
  for (const f of buyFills.data) {
    if (f.order_id == null) continue;
    const id = Number(f.order_id);
    const current = fillsByOrder.get(id) ?? { qty: 0, cost: 0 };
    current.qty += Number(f.qty || 0);
    current.cost += Number(f.qty || 0) * Number(f.price || 0);
    fillsByOrder.set(id, current);
  }
  const recentOrders = collapseRecentOrders(
    (recentOrdersRaw ?? []).map((o: Record<string, any>) => {
      const f = fillsByOrder.get(Number(o.id));
      const { signal_p, signal_m, signal_question, signal_reset, ...rest } = o;
      const signal_json: Record<string, unknown> = {};
      if (signal_p != null) signal_json.p = signal_p;
      if (signal_m != null) signal_json.m = signal_m;
      if (signal_question) signal_json.question = signal_question;
      if (signal_reset === true) signal_json.paper_reset = true;
      return { ...rest, signal_json, fill_price: f && f.qty > 0 ? f.cost / f.qty : null };
    }),
    marketQuestions,
  ).slice(0, 12);

  const invested = cumulativeInvested(buyFills.data, strategyList);
  const totalInvested = Object.values(invested).reduce((a, b) => a + b, 0);

  return c.json({
    generated_at: new Date().toISOString(),
    heartbeats,
    funnel: {
      candidates_today: candidatesToday ?? 0,
      forecasts_today: forecastsToday ?? 0,
      orders_today: ordersToday ?? 0,
      fills_today: fillsToday ?? 0,
      chain_signals_today: chainSignalsToday ?? 0,
      candidates_total: candidatesAll ?? 0,
      forecasts_total: forecastsAll ?? 0,
    },
    empty_reasons: emptyReasons,
    calibration: {
      n: predCal.n,
      mean_brier_ai: predCal.brier_ai,
      mean_brier_market: predCal.brier_market,
      ai_beats_market:
        predCal.brier_ai != null && predCal.brier_market != null
          ? predCal.brier_ai < predCal.brier_market
          : null,
    },
    portfolio: {
      total: {
        ...totalPortfolio,
        invested_usd: buyFills.error ? null : totalInvested,
      },
      strategies: strategyList.map((s) => ({
        ...s,
        invested_usd: buyFills.error ? null : (invested[s.strategy] ?? 0),
      })),
      equity_series: equitySeries,
    },
    ai_edge: {
      pred: {
        ...predCal,
        top_positive: topPositivePred.slice(0, 5),
        arms: calibrationGroups.map((g) => ({
          prompt_version: g.prompt_version,
          model: g.model,
          models: g.models,
          active: g === activeGroup,
          ...g.bucket,
        })),
      },
      crypto: cryptoEvidence,
      chain: chainEvidence,
    },
    alerts,
    open_positions: openPositions,
    promotion,
    recent_orders: recentOrders,
    trend: (() => {
      const epoch = epochs.get("crypto_tsmom_daily");
      const ctrl = (controls ?? []).find((row) => String(row.strategy) === "crypto_tsmom_daily");
      const summary = summaryByStrategy.crypto_tsmom_daily;
      const snaps = (snapshots ?? []).filter((row) => String(row.strategy) === "crypto_tsmom_daily");
      return buildTrendStatus({
        epochStartedAt: epoch?.started_at ? String(epoch.started_at) : null,
        nowMs: Date.now(),
        bankroll: Number(ctrl?.bankroll_usd ?? summary?.bankroll_usd ?? 200),
        equity: Number(summary?.equity_usd ?? ctrl?.bankroll_usd ?? 200),
        todayPnl: Number(summary?.today_pnl_usd ?? 0),
        dailyLossLimit: Number(ctrl?.daily_loss_limit_usd ?? 20),
        haltDrawdown: 0.2,
        snapshots: snaps,
        btcCloses: [...(btcKlines.data ?? [])]
          .reverse()
          .map((row: Record<string, unknown>) => ({
            t: String(row.open_time ?? ""),
            close: Number(row.close ?? 0),
          })),
        dailyRun: (dailyRuns.data ?? [])[0] ?? null,
      });
    })(),
  });
});

app.get("/api/chain", async (c) => {
  const db = supabase(c.env);
  const since = new Date(Date.now() - 24 * 3600_000).toISOString();
  const [{ data: pairs, error: pErr }, { data: signals, error: sErr }] = await Promise.all([
    db
      .from("chain_pairs")
      .select(
        "chain_id,pair_address,base_symbol,quote_symbol,dex_id,url,price_usd,liquidity_usd,fdv," +
          "volume_h1,volume_h24,price_change_m5,price_change_h1,price_change_h24,txns_h1_buys,txns_h1_sells",
      )
      .order("volume_h24", { ascending: false, nullsFirst: false })
      .limit(50),
    db
      .from("chain_signals")
      .select("id,chain_id,pair_address,kind,score,reason,created_at")
      .gte("created_at", since)
      .order("created_at", { ascending: false })
      .limit(100),
  ]);
  if (pErr || sErr) {
    return c.json(
      {
        error: pErr?.message || sErr?.message || "chain query failed",
        pairs: [],
        signals: [],
        generated_at: new Date().toISOString(),
      },
      500,
    );
  }
  return c.json({
    lane: "CHAIN",
    pairs: pairs ?? [],
    signals: signals ?? [],
    generated_at: new Date().toISOString(),
  });
});

app.get("/api/exec", async (c) => {
  const db = supabase(c.env);
  const todayStart = new Date();
  todayStart.setUTCHours(0, 0, 0, 0);
  const dayIso = todayStart.toISOString();
  const [{ data: controls }, { data: positions }, { data: orders }, { data: snapshots }] =
    await Promise.all([
      db.from("exec_controls").select("*").order("strategy"),
      db.from("exec_positions").select("*").order("updated_at", { ascending: false }),
      db
        .from("exec_orders")
        .select("id,strategy,lane,symbol_or_market,side,qty,limit_price,status,reject_reason,mode,created_at")
        .order("created_at", { ascending: false })
        .limit(50),
      recentSnapshots(db, 1500),
    ]);

  const { equityByStrategy, todayPnlByStrategy, summaryByStrategy } = summarizeStrategyEquity({
    controls: controls ?? [],
    snapshots: snapshots ?? [],
    positions: positions ?? [],
    dayIso,
  });

  revaluePredPortfolio(summaryByStrategy, positions ?? [], await loadPredMarks(db, positions ?? []));
  for (const [name, s] of Object.entries(summaryByStrategy)) {
    if (name in todayPnlByStrategy) todayPnlByStrategy[name] = s.today_pnl_usd;
  }

  const byLane: Record<
    string,
    {
      mode: string;
      halted: boolean;
      today_pnl: number;
      loss_limit: number;
      strategy: string;
      equity_usd: number;
      realized_usd: number;
      unrealized_usd: number;
    }[]
  > = { PRED: [], CRYPTO: [], CHAIN: [] };
  for (const ctrl of controls ?? []) {
    const strat = String(ctrl.strategy);
    const lane = String(ctrl.lane || "CRYPTO");
    const summary = summaryByStrategy[strat];
    const entry = {
      strategy: strat,
      mode: String(ctrl.mode),
      halted: Boolean(ctrl.halted),
      today_pnl: summary?.today_pnl_usd ?? 0,
      loss_limit: Number(ctrl.daily_loss_limit_usd),
      equity_usd: summary?.equity_usd ?? Number(ctrl.bankroll_usd ?? 0),
      realized_usd: summary?.realized_usd ?? 0,
      unrealized_usd: summary?.unrealized_usd ?? 0,
    };
    if (lane in byLane) byLane[lane].push(entry);
    else byLane.CRYPTO.push(entry);
  }

  return c.json({
    generated_at: new Date().toISOString(),
    controls: controls ?? [],
    positions: positions ?? [],
    orders: orders ?? [],
    today_pnl_by_strategy: todayPnlByStrategy,
    strategy_summaries: summaryByStrategy,
    by_lane: byLane,
    equity_series: equityByStrategy,
  });
});

const PROMOTION: Record<string, { min_samples: number; max_drawdown_pct: number }> = {
  cex_ma_paper: { min_samples: 20, max_drawdown_pct: 25 },
  pred_edge_paper: { min_samples: 100, max_drawdown_pct: 10 },
  polymarket_prob: { min_samples: 100, max_drawdown_pct: 10 },
  crypto_tsmom_daily: { min_samples: 20, max_drawdown_pct: 25 },
  pred_struct_arb: { min_samples: 50, max_drawdown_pct: 10 },
  crypto_funding_carry: { min_samples: 30, max_drawdown_pct: 15 },
};

app.get("/api/strategies", async (c) => {
  const db = supabase(c.env);
  const [{ data: controls, error: controlsError }, { data: runs, error: runsError }] =
    await Promise.all([
      db.from("exec_controls").select("*"),
      db
        .from("backtest_runs")
        .select("id,strategy,strategy_version,params,started_at,finished_at,report,created_at")
        .order("id", { ascending: false })
        .limit(50),
    ]);
  if (controlsError) return c.json({ strategies: [], error: controlsError.message });
  const latest = new Map<string, Record<string, unknown>>();
  if (!runsError) {
    for (const run of runs ?? []) {
      const name = String(run.strategy);
      const segment = (run.params as Record<string, unknown> | null)?.segment;
      if (segment && segment !== "full") continue;
      if (!latest.has(name)) latest.set(name, run);
    }
  }
  const strategies = (controls ?? []).map((row) => {
    const name = String(row.strategy);
    const promo = PROMOTION[name] ?? { min_samples: 20, max_drawdown_pct: 25 };
    const run = latest.get(name) ?? (name === "cex_ma_paper" ? latest.get("cex_ma") : undefined);
    const report = (run?.report ?? null) as Record<string, unknown> | null;
    return {
      strategy: name,
      lane: row.lane,
      mode: row.mode,
      halted: row.halted,
      bankroll_usd: row.bankroll_usd,
      version: run ? String(run.strategy_version ?? "") : null,
      trades: report && report.trades != null ? Number(report.trades) : null,
      max_drawdown: report && report.max_drawdown != null ? Number(report.max_drawdown) : null,
      pnl: report && report.pnl != null ? Number(report.pnl) : null,
      benchmark_pnl: report && report.benchmark_pnl != null ? Number(report.benchmark_pnl) : null,
      excess_pnl: report && report.excess_pnl != null ? Number(report.excess_pnl) : null,
      min_samples: promo.min_samples,
      max_drawdown_pct: promo.max_drawdown_pct,
    };
  });
  return c.json({ strategies, error: runsError ? runsError.message : null });
});

app.get("/api/equity", async (c) => {
  const strategy = c.req.query("strategy") ?? "";
  const db = supabase(c.env);
  const { data, error } = await recentSnapshots(db, 500, strategy || undefined);
  if (error) return c.json({ points: [], error });
  return c.json({ points: data });
});

app.get("/api/orders", async (c) => {
  const db = supabase(c.env);
  const parseIntParam = (raw: string | undefined, fallback: number) => {
    if (raw == null || raw === "") return fallback;
    const n = Number(raw);
    return Number.isInteger(n) ? n : NaN;
  };
  const limit = parseIntParam(c.req.query("limit"), 50);
  const offset = parseIntParam(c.req.query("offset"), 0);
  const status = c.req.query("status") || "all";
  if (
    !Number.isFinite(limit) || limit < 1 || limit > 200 ||
    !Number.isFinite(offset) || offset < 0 ||
    !["all", "filled", "rejected"].includes(status)
  ) {
    return c.json({ orders: [], total: 0, error: "Invalid pagination or status" }, 400);
  }
  let query = db
    .from("exec_orders")
    .select(
      "id,strategy,lane,symbol_or_market,side,qty,limit_price,status,reject_reason,created_at,data_flag," +
        "exec_fills(price,qty),signal_p:signal_json->p,signal_m:signal_json->m,signal_question:signal_json->>question",
      { count: "exact" },
    );
  if (status === "filled") query = query.in("status", ["filled", "partial"]);
  if (status === "rejected") query = query.eq("status", "rejected");
  const { data, error, count } = await query
    .order("created_at", { ascending: false })
    .order("id", { ascending: false })
    .range(offset, offset + limit - 1);
  if (error) return c.json({ orders: [], total: 0, error: error.message });

  const raw = (data ?? []) as unknown as Array<Record<string, unknown>>;
  const predIds = [
    ...new Set(
      raw.filter((o) => o.lane === "PRED").map((o) => String(o.symbol_or_market ?? "")).filter(Boolean),
    ),
  ];
  const titles = new Map<string, string>();
  if (predIds.length) {
    const { data: markets } = await db.from("markets").select("market_id,question").in("market_id", predIds);
    for (const m of markets ?? []) {
      if (m.question) titles.set(String(m.market_id), String(m.question));
    }
  }
  const orders = raw.map(({ signal_p, signal_m, signal_question, exec_fills, ...o }) => {
    const signal: Record<string, unknown> = {};
    if (signal_p != null) signal.p = signal_p;
    if (signal_m != null) signal.m = signal_m;
    const fills = (Array.isArray(exec_fills) ? exec_fills : exec_fills ? [exec_fills] : []) as Array<{
      price: number;
      qty: number;
    }>;
    const filledQty = fills.reduce((a, f) => a + Number(f.qty || 0), 0);
    const fillPrice =
      filledQty > 0 ? fills.reduce((a, f) => a + Number(f.price) * Number(f.qty), 0) / filledQty : null;
    return {
      ...o,
      fill_price: fillPrice,
      title: titles.get(String(o.symbol_or_market ?? "")) || signal_question || null,
      signal_json: signal,
    };
  });
  const total = count ?? offset + orders.length;
  return c.json({
    orders,
    total,
    limit,
    offset,
    has_more: offset + orders.length < total,
  });
});

app.get("/api/forecasts/:id", async (c) => {
  const id = Number(c.req.param("id"));
  if (!Number.isInteger(id) || id <= 0) return c.json({ error: "Invalid forecast id" }, 400);
  const db = supabase(c.env);
  const { data, error } = await db
    .from("forecasts")
    .select("id,rationale,counterargument")
    .eq("id", id)
    .maybeSingle();
  if (error) return c.json({ error: error.message }, 500);
  if (!data) return c.json({ error: "Forecast not found" }, 404);
  return c.json({
    id: data.id,
    rationale: data.rationale ?? "",
    counterargument: data.counterargument ?? "",
  });
});

app.get("/api/orders/:id", async (c) => {
  const id = Number(c.req.param("id"));
  if (!Number.isInteger(id) || id <= 0) return c.json({ error: "Invalid order id" }, 400);
  const db = supabase(c.env);
  const { data, error } = await db
    .from("exec_orders")
    .select("id,quote_snapshot")
    .eq("id", id)
    .maybeSingle();
  if (error) return c.json({ error: error.message }, 500);
  if (!data) return c.json({ error: "Order not found" }, 404);
  return c.json({ id: data.id, quote_snapshot: data.quote_snapshot ?? null });
});

app.get("/api/backtests", async (c) => {
  const db = supabase(c.env);
  const { data, error } = await db
    .from("backtest_runs")
    .select("id,strategy,strategy_version,params,started_at,finished_at,report,created_at")
    .order("id", { ascending: false })
    .limit(20);
  if (error) return c.json({ runs: [], error: error.message });
  return c.json({ runs: data ?? [] });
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
  const { data } = await fetchAllRows(
    db,
    "outcomes",
    "id,forecast_id,brier_ai,brier_market,outcome,created_at,market_id,forecasts(id,created_at,prompt_version,model)",
  );
  const rows: Array<Record<string, any>> = data ?? [];
  const n = rows.length;
  const avgAi = n ? rows.reduce((s, r) => s + Number(r.brier_ai), 0) / n : null;
  const avgM = n ? rows.reduce((s, r) => s + Number(r.brier_market), 0) / n : null;

  const deduped = dedupeOutcomes(rows);
  const nd = deduped.length;
  const avgAiD = nd ? deduped.reduce((s, r) => s + Number(r.brier_ai), 0) / nd : null;
  const avgMD = nd ? deduped.reduce((s, r) => s + Number(r.brier_market), 0) / nd : null;

  return c.json({
    n,
    mean_brier_ai: avgAi,
    mean_brier_market: avgM,
    ai_beats_market: avgAi != null && avgM != null ? avgAi < avgM : null,
    deduped: {
      n: nd,
      mean_brier_ai: avgAiD,
      mean_brier_market: avgMD,
      ai_beats_market: avgAiD != null && avgMD != null ? avgAiD < avgMD : null,
    },
    rows,
  });
});

app.get("/api/evidence", async (c) => {
  const db = supabase(c.env);
  const { data, error } = await fetchAllRows(
    db,
    "outcomes",
    "id,forecast_id,market_id,outcome,brier_ai,brier_market,created_at,forecasts(id,p,m,created_at,prompt_version,model,fee_rate,market_snapshots(spread),candidates(spread))",
  );
  const raw = dedupeOutcomes<Record<string, unknown>>(data ?? []);
  const groups = groupCalibrationByVersion(raw);
  // Same arm as the headline PRED verdict: the active prompt version, newest model.
  const active = groups.find((g) => g.prompt_version === ACTIVE_PRED_PROMPT_VERSION);
  const arm = active ? { prompt_version: active.prompt_version, model: active.model } : null;
  const rows = evidenceRows(raw, arm);
  const activeShadow = shadowReturns(rows);
  return c.json({
    ...buildEvidence(rows),
    shadow: activeShadow,
    shadow_arms: groups.map((g) => ({
      prompt_version: g.prompt_version,
      model: g.models?.join(", ") || g.model,
      active: g === active,
      ...(g === active ? activeShadow : shadowReturns(evidenceRows(raw, g))),
    })),
    prompt_version: arm?.prompt_version ?? null,
    model: arm?.model ?? null,
    ...(error ? { error: error.message } : {}),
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
  const rawSide = String(payload.side).toLowerCase();
  const side = rawSide === "yes" || rawSide === "buy" || rawSide === "long" ? "buy" : "sell";
  const ledger = await db.from("exec_fills").insert({
    order_id: null,
    price,
    qty,
    fee_usd: fee,
    slippage_usd: 0,
    mode: "paper",
    source: "manual",
    strategy: "polymarket_prob",
    lane: "PRED",
    symbol_or_market: String(payload.market_id),
    side,
    realized_pnl_usd: side === "buy" ? -fee : null,
    venue_fill_id: payload.decision_id ? `decision:${payload.decision_id}` : null,
  });
  return c.json({ ok: true, ledger: ledger.error ? "pending_migration" : "recorded" });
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
    if (!isAllowedChat(chatId, c.env.TELEGRAM_ALLOWED_CHAT_IDS)) {
      return c.json({ ok: true });
    }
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
  if (!isAllowedChat(cb.message?.chat.id, c.env.TELEGRAM_ALLOWED_CHAT_IDS)) {
    return c.json({ ok: true });
  }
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
