import { Hono } from "hono";
import type { Env } from "./env";
import { supabase } from "./db";
import {
  backtestEdgeOk,
  buildDeskAlerts,
  buildEvidence,
  collapseRecentOrders,
  evidenceRows,
  computePredCalibration,
  groupCalibrationByVersion,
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
        .select(
          "id,candidate_id,venue,market_id,p,m,rationale,counterargument,confidence,prompt_version,created_at",
        )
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
            prompt_version: forecast.prompt_version ?? null,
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
  let query = db.from("equity_snapshots").select("*").order("ts", { ascending: false }).limit(limit);
  if (strategy) query = query.eq("strategy", strategy);
  const { data, error } = await query;
  return { data: [...(data ?? [])].reverse(), error: error?.message ?? null };
}

async function fetchChainReturns(
  db: ReturnType<typeof supabase>,
  sinceIso: string,
): Promise<Record<string, unknown>[]> {
  const pageSize = 1000;
  const rows: Record<string, unknown>[] = [];
  for (let from = 0; from < 20_000; from += pageSize) {
    const { data, error } = await db
      .from("chain_signals")
      .select("kind,created_at,ret_1h,ret_4h,ret_24h")
      .gte("created_at", sinceIso)
      .order("id", { ascending: false })
      .range(from, from + pageSize - 1);
    if (error || !data) break;
    rows.push(...data);
    if (data.length < pageSize) break;
  }
  return rows;
}

/** Keep in step with PRED_PROMPT_VERSION / PRED_PROMPT_VARIANT on the Fly runner. */
const ACTIVE_PRED_PROMPT_VERSION = "v0.1.0";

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
      if (m.category) out.set(String(m.market_id), String(m.category));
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

app.get("/api/overview", async (c) => {
  const db = supabase(c.env);
  const todayStart = new Date();
  todayStart.setUTCHours(0, 0, 0, 0);
  const dayIso = todayStart.toISOString();
  const sevenDaysIso = new Date(Date.now() - 7 * 86_400_000).toISOString();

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
    db.from("outcomes").select("market_id,brier_ai,brier_market,created_at,forecasts(prompt_version,model)"),
    db.from("exec_orders").select("*").order("created_at", { ascending: false }).limit(40),
    db.from("exec_controls").select("*").order("strategy"),
    db.from("exec_positions").select("*").order("updated_at", { ascending: false }),
    recentSnapshots(db, 1500),
    db.from("markets").select("market_id,question,category").limit(600),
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
      .select("id,strategy,strategy_version,report,created_at")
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
  for (const m of markets ?? []) {
    const mid = String(m.market_id ?? "");
    if (!mid) continue;
    if (m.question) marketQuestions.set(mid, String(m.question));
    if (m.category) marketCategory.set(mid, String(m.category));
  }
  const predYesPrices = new Map<string, number>();
  for (const cand of recentCandidates ?? []) {
    const mid = String(cand.market_id ?? "");
    if (!mid) continue;
    if (cand.question && !marketQuestions.has(mid)) {
      marketQuestions.set(mid, String(cand.question));
    }
    if (cand.category && !marketCategory.has(mid)) {
      marketCategory.set(mid, String(cand.category));
    }
    if (!predYesPrices.has(mid) && cand.yes_price != null) {
      predYesPrices.set(mid, Number(cand.yes_price));
    }
  }

  // Categories come from `markets` for every settled market, not just the first 600 listed.
  const settledIds = [...new Set((outcomes ?? []).map((r) => String(r.market_id ?? "")).filter(Boolean))];
  const settledCategory = await fetchMarketCategories(db, settledIds);
  const calibrationGroups = groupCalibrationByVersion(outcomes ?? []);
  // Same selection as the Python gate: the active prompt version, newest model.
  const activeGroup = calibrationGroups.find((g) => g.prompt_version === ACTIVE_PRED_PROMPT_VERSION);
  const outcomeRows = (outcomes ?? [])
    .filter((r) => {
      const fc = Array.isArray(r.forecasts) ? r.forecasts[0] : r.forecasts;
      return (
        activeGroup != null &&
        fc?.prompt_version === activeGroup.prompt_version &&
        fc?.model === activeGroup.model
      );
    })
    .map((r) => ({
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
    const cat = String(cand.category || marketCategory.get(mid) || "");
    const bucket = cat && predCal.by_category[cat]?.n >= 10 ? predCal.by_category[cat] : predCal;
    const pCal = m + bucket.shrinkage_w * (fc.p - m);
    const netEdge = Math.abs(pCal - m) - 0.015;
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
    fetchBinancePrices(openCryptoSymbols),
    openPredIds.length
      ? db
          .from("candidates")
          .select("market_id,question,yes_price,created_at")
          .in("market_id", openPredIds)
          .order("created_at", { ascending: false })
          .limit(200)
      : Promise.resolve({ data: [] as Record<string, unknown>[] }),
  ]);
  const seenOpenPred = new Set<string>();
  for (const cand of openPredCands.data ?? []) {
    const mid = String(cand.market_id ?? "");
    if (!mid || seenOpenPred.has(mid)) continue;
    seenOpenPred.add(mid);
    if (cand.yes_price != null) predYesPrices.set(mid, Number(cand.yes_price));
    if (cand.question && !marketQuestions.has(mid)) marketQuestions.set(mid, String(cand.question));
  }

  const openPositions = enrichOpenPositions({
    positions: positions ?? [],
    marketQuestions,
    predYesPrices,
    cryptoMarks,
  });

  // Backtest evidence (with cex_ma <-> cex_ma_paper alias support)
  const latestBacktest = new Map<string, Record<string, unknown>>();
  for (const run of backtestRuns ?? []) {
    const st = String(run.strategy ?? "");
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

  const alerts = buildDeskAlerts({
    controls: controls ?? [],
    openPositions,
    predCalibration: predCal,
    heartbeats,
  });

  const promotion = (controls ?? []).map((ctrl) => {
    const name = String(ctrl.strategy);
    const lane = String(ctrl.lane || "CRYPTO");
    const promo = PROMOTION[name] ?? { min_samples: 20, max_drawdown_pct: 25 };
    const run = resolveBacktest(name);
    const rep = (run?.report ?? null) as Record<string, unknown> | null;
    const btTrades = rep?.trades != null ? Number(rep.trades) : 0;
    const samples = lane === "PRED" ? Math.max(btTrades, predCal.n) : btTrades;
    const maxDdPct = rep?.max_drawdown != null ? Number(rep.max_drawdown) * 100 : null;
    const edgeOk = lane === "PRED" ? (predCal.skill ?? -1) > 0 : backtestEdgeOk(rep);
    const ddOk = maxDdPct == null || maxDdPct <= promo.max_drawdown_pct;
    const stage =
      String(ctrl.mode) === "live"
        ? "LIVE"
        : samples >= promo.min_samples && ddOk && edgeOk
          ? "READY"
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
      last_activity_at: lastActivity.get(name) ?? null,
    };
  });

  const recentOrders = collapseRecentOrders(recentOrdersRaw ?? [], marketQuestions).slice(0, 12);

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
      total: totalPortfolio,
      strategies: strategyList,
      equity_series: equitySeries,
    },
    ai_edge: {
      pred: {
        ...predCal,
        top_positive: topPositivePred.slice(0, 5),
        arms: calibrationGroups.map((g) => ({
          prompt_version: g.prompt_version,
          model: g.model,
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
  });
});

app.get("/api/chain", async (c) => {
  const db = supabase(c.env);
  const since = new Date(Date.now() - 24 * 3600_000).toISOString();
  const [{ data: pairs, error: pErr }, { data: signals, error: sErr }] = await Promise.all([
    db
      .from("chain_pairs")
      .select("*")
      .order("volume_h24", { ascending: false, nullsFirst: false })
      .limit(50),
    db
      .from("chain_signals")
      .select("*")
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
      db.from("exec_orders").select("*").order("created_at", { ascending: false }).limit(50),
      recentSnapshots(db, 1500),
    ]);

  const { equityByStrategy, todayPnlByStrategy, summaryByStrategy } = summarizeStrategyEquity({
    controls: controls ?? [],
    snapshots: snapshots ?? [],
    positions: positions ?? [],
    dayIso,
  });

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
        .select("id,strategy,strategy_version,report,created_at")
        .order("id", { ascending: false })
        .limit(50),
    ]);
  if (controlsError) return c.json({ strategies: [], error: controlsError.message });
  const latest = new Map<string, Record<string, unknown>>();
  if (!runsError) {
    for (const run of runs ?? []) {
      const name = String(run.strategy);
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
  const pageSize = 1000;
  const orders: Record<string, unknown>[] = [];
  let from = 0;
  let total: number | null = null;
  for (;;) {
    const { data, error, count } = await db
      .from("exec_orders")
      .select("*", { count: "exact" })
      .order("created_at", { ascending: false })
      .range(from, from + pageSize - 1);
    if (error) return c.json({ orders: [], total: 0, error: error.message });
    if (total == null) total = count ?? null;
    const rows = data ?? [];
    orders.push(...rows);
    if (rows.length < pageSize || orders.length >= 20000) break;
    from += pageSize;
  }
  return c.json({ orders, total: total ?? orders.length });
});

app.get("/api/backtests", async (c) => {
  const db = supabase(c.env);
  const { data, error } = await db
    .from("backtest_runs")
    .select("id,strategy,strategy_version,report,created_at")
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
  const { data } = await db
    .from("outcomes")
    .select("brier_ai,brier_market,outcome,created_at,market_id")
    .order("created_at", { ascending: true });
  const rows = data ?? [];
  const n = rows.length;
  const avgAi = n ? rows.reduce((s, r) => s + Number(r.brier_ai), 0) / n : null;
  const avgM = n ? rows.reduce((s, r) => s + Number(r.brier_market), 0) / n : null;

  // Deduped: earliest outcome per market_id (reduces repeat-forecast bias).
  const firstByMarket = new Map<string, (typeof rows)[number]>();
  for (const r of rows) {
    const key = String(r.market_id);
    if (!firstByMarket.has(key)) firstByMarket.set(key, r);
  }
  const deduped = [...firstByMarket.values()];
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
  const { data, error } = await db
    .from("outcomes")
    .select("market_id,outcome,brier_ai,brier_market,created_at,forecasts(p,m,prompt_version,model)")
    .order("created_at", { ascending: true });
  const raw = data ?? [];
  // Same arm as the headline PRED verdict: the active prompt version, newest model.
  const active = groupCalibrationByVersion(raw).find(
    (g) => g.prompt_version === ACTIVE_PRED_PROMPT_VERSION,
  );
  const arm = active ? { prompt_version: active.prompt_version, model: active.model } : null;
  return c.json({
    ...buildEvidence(evidenceRows(raw, arm)),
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
