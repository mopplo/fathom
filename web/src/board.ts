import {
  DEFAULT_SEED,
  benjaminiHochberg,
  median as medianOf,
  seededRandom,
  medianCi,
  signTestPValueGreater,
  skillCi,
  wilsonCi,
} from "./stats.ts";
import { isStaleMark } from "./marks.ts";
import { CONSERVATIVE_POLYMARKET_RATE, forecastFeeRate, shadowEntry } from "./fees.ts";

export type Lane = "PRED" | "CRYPTO" | "CHAIN";

export function parseClobTokenIds(raw: unknown): string[] {
  if (!raw || typeof raw !== "object") return [];
  const row = raw as Record<string, unknown>;
  let tokens = row.clobTokenIds;
  if (typeof tokens === "string") {
    try {
      tokens = JSON.parse(tokens);
    } catch {
      return [];
    }
  }
  if (!Array.isArray(tokens)) return [];
  return tokens.map((t) => String(t)).filter(Boolean);
}

export function laneForVenue(venue: string | null | undefined): Lane {
  const v = (venue || "").toLowerCase();
  if (v === "polymarket") return "PRED";
  if (v === "cex" || v === "binance" || v.endsWith("usdt")) return "CRYPTO";
  return "CHAIN";
}

export function liveEdge(p: number | null | undefined, mid: number | null | undefined): number | null {
  if (p == null || mid == null || Number.isNaN(p) || Number.isNaN(mid)) return null;
  return p - mid;
}

/** Beating buy-and-hold in a falling market by sitting in cash is not an edge. */
export function backtestEdgeOk(report: Record<string, unknown> | null | undefined): boolean {
  if (report?.pnl == null || Number(report.pnl) <= 0) return false;
  return report.excess_pnl == null || Number(report.excess_pnl) > 0;
}

export function hoursToEnd(endTime: string | null | undefined, now = Date.now()): number | null {
  if (!endTime) return null;
  const t = Date.parse(endTime);
  if (Number.isNaN(t)) return null;
  return (t - now) / 3600000;
}

export type StrategyEquitySummary = {
  strategy: string;
  lane: string;
  mode: string;
  halted: boolean;
  halt_reason: string;
  bankroll_usd: number;
  equity_usd: number;
  realized_usd: number;
  unrealized_usd: number;
  today_pnl_usd: number;
  loss_limit: number;
};

export function summarizeStrategyEquity({
  controls,
  snapshots,
  positions,
  dayIso,
}: {
  controls: Array<Record<string, unknown>>;
  snapshots: Array<Record<string, unknown>>;
  positions: Array<Record<string, unknown>>;
  dayIso: string;
}): {
  equityByStrategy: Record<string, { t: string; equity: number }[]>;
  todayPnlByStrategy: Record<string, number>;
  summaryByStrategy: Record<string, StrategyEquitySummary>;
} {
  const equityByStrategy: Record<string, { t: string; equity: number }[]> = {};
  const snapsByStrategy: Record<string, Array<Record<string, unknown>>> = {};
  for (const s of snapshots) {
    const strat = String(s.strategy ?? "");
    if (!strat) continue;
    const eq = Number(s.cash ?? 0) + Number(s.mtm_value ?? 0);
    if (!equityByStrategy[strat]) equityByStrategy[strat] = [];
    equityByStrategy[strat].push({ t: String(s.ts ?? ""), equity: eq });
    if (!snapsByStrategy[strat]) snapsByStrategy[strat] = [];
    snapsByStrategy[strat].push(s);
  }

  const realizedFallback: Record<string, number> = {};
  for (const p of positions) {
    const strat = String(p.strategy ?? "");
    if (!strat) continue;
    realizedFallback[strat] = (realizedFallback[strat] ?? 0) + Number(p.realized_pnl_usd ?? 0);
  }

  const todayPnlByStrategy: Record<string, number> = {};
  const summaryByStrategy: Record<string, StrategyEquitySummary> = {};

  for (const ctrl of controls) {
    const strat = String(ctrl.strategy ?? "");
    if (!strat) continue;
    const bankroll = Number(ctrl.bankroll_usd ?? 0);
    const list = snapsByStrategy[strat] ?? [];
    const last = list.length ? list[list.length - 1] : null;
    let equityUsd: number;
    let realizedUsd: number;
    let unrealizedUsd: number;
    let todayPnl = 0;

    if (last) {
      equityUsd = Number(last.cash ?? 0) + Number(last.mtm_value ?? 0);
      realizedUsd = Number(last.realized ?? 0);
      unrealizedUsd = Number(last.unrealized ?? 0);
      const firstToday = list.find((row) => String(row.ts ?? "") >= dayIso);
      if (firstToday) {
        const baseline = Number(firstToday.cash ?? 0) + Number(firstToday.mtm_value ?? 0);
        todayPnl = equityUsd - baseline;
      }
    } else {
      realizedUsd = realizedFallback[strat] ?? 0;
      unrealizedUsd = 0;
      equityUsd = bankroll + realizedUsd;
    }

    todayPnlByStrategy[strat] = todayPnl;
    summaryByStrategy[strat] = {
      strategy: strat,
      lane: String(ctrl.lane || "CRYPTO"),
      mode: String(ctrl.mode || "paper"),
      halted: Boolean(ctrl.halted),
      halt_reason: String(ctrl.halt_reason || ""),
      bankroll_usd: bankroll,
      equity_usd: equityUsd,
      realized_usd: realizedUsd,
      unrealized_usd: unrealizedUsd,
      today_pnl_usd: todayPnl,
      loss_limit: Number(ctrl.daily_loss_limit_usd ?? 0),
    };
  }

  return { equityByStrategy, todayPnlByStrategy, summaryByStrategy };
}

export type CalibrationBucket = {
  n: number;
  brier_ai: number | null;
  brier_market: number | null;
  skill: number | null;
  skill_ci_low: number | null;
  skill_ci_high: number | null;
  shrinkage_w: number;
  status: "cold_start" | "blocked_negative_skill" | "blocked_uncertain" | "blocked_unprofitable" | "calibrated";
};

export type PredCalibrationSummary = CalibrationBucket & {
  by_category: Record<string, CalibrationBucket>;
};

function calcBucket(rows: Array<{ brier_ai: number; brier_market: number }>): CalibrationBucket {
  const n = rows.length;
  if (n === 0) {
    return {
      n: 0,
      brier_ai: null,
      brier_market: null,
      skill: null,
      skill_ci_low: null,
      skill_ci_high: null,
      shrinkage_w: 0.0,
      status: "cold_start",
    };
  }
  const ci = skillCi(
    rows.map((r) => r.brier_ai),
    rows.map((r) => r.brier_market),
  );
  const ciLow = ci ? ci[0] : null;
  const ciHigh = ci ? ci[1] : null;
  const brierAi = rows.reduce((s, r) => s + r.brier_ai, 0) / n;
  const brierMkt = rows.reduce((s, r) => s + r.brier_market, 0) / n;
  const skill = brierMkt > 1e-9 ? 1.0 - brierAi / brierMkt : 0.0;
  if (n < 100) {
    return {
      n,
      brier_ai: brierAi,
      brier_market: brierMkt,
      skill,
      skill_ci_low: ciLow,
      skill_ci_high: ciHigh,
      shrinkage_w: 0.0,
      status: "cold_start",
    };
  }
  if (skill <= 0) {
    return {
      n,
      brier_ai: brierAi,
      brier_market: brierMkt,
      skill,
      skill_ci_low: ciLow,
      skill_ci_high: ciHigh,
      shrinkage_w: 0.0,
      status: "blocked_negative_skill",
    };
  }
  if (ciLow == null || ciLow <= 0) {
    return {
      n,
      brier_ai: brierAi,
      brier_market: brierMkt,
      skill,
      skill_ci_low: ciLow,
      skill_ci_high: ciHigh,
      shrinkage_w: 0.0,
      status: "blocked_uncertain",
    };
  }
  const sampleConf = n / (n + 30.0);
  const skillScale = Math.min(1.0, skill / 0.1);
  return {
    n,
    brier_ai: brierAi,
    brier_market: brierMkt,
    skill,
    skill_ci_low: ciLow,
    skill_ci_high: ciHigh,
    shrinkage_w: Math.max(0, Math.min(1, skillScale * sampleConf)),
    status: "calibrated",
  };
}

type CalRow = { brier_ai: number; brier_market: number; category?: string; raw?: Record<string, unknown> };

function shadowTotal(rows: CalRow[]): number {
  let total = 0;
  for (const item of rows) {
    const r = item.raw;
    if (!r) continue;
    const fc = forecastOf(r);
    if (!fc || fc.p == null || fc.m == null) continue;
    const outcome = String(r.outcome ?? "").toLowerCase();
    if (outcome !== "yes" && outcome !== "no") continue;
    const p = Number(fc.p);
    const m = Number(fc.m);
    if (!Number.isFinite(p) || !(m > 0 && m < 1)) continue;
    const spread = forecastSpread(fc);
    const entry = shadowEntry(m, spread, forecastFeeRate(fc));
    if (entry >= 1 || p - entry < 0.08 - 1e-12) continue;
    total += (outcome === "yes" ? 1 : 0) / entry - 1;
  }
  return total;
}

function gatedBucket(rows: CalRow[]): CalibrationBucket {
  const bucket = calcBucket(rows);
  if (bucket.status === "calibrated" && shadowTotal(rows) <= 0) {
    return { ...bucket, shrinkage_w: 0, status: "blocked_unprofitable" };
  }
  return bucket;
}

export function computePredCalibration(
  rows: Array<Record<string, unknown>>,
): PredCalibrationSummary {
  const clean: CalRow[] = [];
  for (const r of dedupeOutcomes(rows)) {
    const ai = Number(r.brier_ai);
    const mkt = Number(r.brier_market);
    if (!Number.isFinite(ai) || !Number.isFinite(mkt)) continue;
    clean.push({
      brier_ai: ai,
      brier_market: mkt,
      category: String(r.category || "").trim().toLowerCase(),
      raw: r,
    });
  }
  const overall = gatedBucket(clean);
  const groups = new Map<string, CalRow[]>();
  for (const r of clean) {
    if (!r.category) continue;
    const g = groups.get(r.category) ?? [];
    g.push(r);
    groups.set(r.category, g);
  }
  const byCategory: Record<string, CalibrationBucket> = {};
  for (const [cat, list] of groups.entries()) {
    let bucket = gatedBucket(list);
    if (overall.shrinkage_w <= 0) {
      bucket = {
        ...bucket,
        shrinkage_w: 0,
        status: bucket.status === "calibrated" ? overall.status : bucket.status,
      };
    }
    byCategory[cat] = bucket;
  }
  return { ...overall, by_category: byCategory };
}

export type CalibrationGroup = {
  prompt_version: string;
  model: string;
  models?: string[];
  last_at: string | null;
  bucket: CalibrationBucket;
};

function forecastOf(r: Record<string, unknown>): Record<string, unknown> | null {
  const fc = Array.isArray(r.forecasts) ? r.forecasts[0] : r.forecasts;
  return (fc as Record<string, unknown> | null | undefined) ?? null;
}

/** v0.2 records the model that actually answered, so its free-router forecasts share one arm. */
export function calibrationArm(fc: Record<string, unknown> | null): { version: string; model: string } {
  const version = String(fc?.prompt_version ?? "unknown");
  const model = String(fc?.model ?? "unknown");
  return { version, model: version.startsWith("v0.2.") ? "free-router" : model };
}

/** Earliest settled forecast for each prompt version, model and market. */
export function dedupeOutcomes<T extends Record<string, unknown>>(rows: T[]): T[] {
  const order = (r: T): [number, number] => {
    const fc = forecastOf(r);
    const t = Date.parse(String(fc?.created_at ?? r.created_at ?? ""));
    const id = Number(r.forecast_id ?? fc?.id ?? 0);
    return [Number.isFinite(t) ? t : Number.MAX_SAFE_INTEGER, Number.isFinite(id) ? id : 0];
  };
  const sorted = [...rows].sort((a, b) => {
    const x = order(a);
    const y = order(b);
    return x[0] - y[0] || x[1] - y[1];
  });
  const seen = new Set<string>();
  const keep = new Set<T>();
  for (const r of sorted) {
    const mid = String(r.market_id ?? "");
    if (mid) {
      const arm = calibrationArm(forecastOf(r));
      const key = JSON.stringify([arm.version, arm.model, mid]);
      if (seen.has(key)) continue;
      seen.add(key);
    }
    keep.add(r);
  }
  return rows.filter((r) => keep.has(r));
}

/** Settled outcomes grouped by the prompt version and model that produced the forecast. */
export function groupCalibrationByVersion(rows: Array<Record<string, unknown>>): CalibrationGroup[] {
  const groups = new Map<string, { version: string; model: string; models: Set<string>; last: string | null; rows: CalRow[] }>();
  for (const r of dedupeOutcomes(rows)) {
    const ai = Number(r.brier_ai);
    const mkt = Number(r.brier_market);
    if (!Number.isFinite(ai) || !Number.isFinite(mkt)) continue;
    const { version, model } = calibrationArm(forecastOf(r));
    const key = `${version}|${model}`;
    const g = groups.get(key) ?? { version, model, models: new Set<string>(), last: null, rows: [] };
    g.models.add(String(forecastOf(r)?.model ?? "unknown"));
    g.rows.push({ brier_ai: ai, brier_market: mkt, raw: r });
    const at = r.created_at ? String(r.created_at) : null;
    if (at && (!g.last || at > g.last)) g.last = at;
    groups.set(key, g);
  }
  return [...groups.values()]
    .map((g) => ({ prompt_version: g.version, model: g.model, models: [...g.models].sort(), last_at: g.last, bucket: gatedBucket(g.rows) }))
    .sort((a, b) => (b.last_at ?? "").localeCompare(a.last_at ?? ""));
}

function shortMarketLabel(symbolOrMarket: string): string {
  if (symbolOrMarket.startsWith("0x") && symbolOrMarket.length > 14) {
    return `${symbolOrMarket.slice(0, 6)}…${symbolOrMarket.slice(-4)}`;
  }
  return symbolOrMarket;
}

export type CollapsedOrder = Record<string, unknown> & {
  title: string;
  repeat_count: number;
};

export function collapseRecentOrders(
  orders: Array<Record<string, unknown>>,
  marketQuestions: Map<string, string>,
): CollapsedOrder[] {
  const out: CollapsedOrder[] = [];
  for (const row of orders) {
    const sym = String(row.symbol_or_market ?? "");
    const sig = (row.signal_json && typeof row.signal_json === "object"
      ? row.signal_json
      : null) as Record<string, unknown> | null;
    const sigQ = sig && typeof sig.question === "string" ? sig.question : "";
    const title = marketQuestions.get(sym) || sigQ || shortMarketLabel(sym);

    const status = String(row.status ?? "");
    const rejectReason = String(row.reject_reason ?? "");
    const prev = out.length ? out[out.length - 1] : null;
    const canMerge =
      prev &&
      status === "rejected" &&
      rejectReason !== "" &&
      String(prev.status ?? "") === "rejected" &&
      String(prev.reject_reason ?? "") === rejectReason &&
      String(prev.strategy ?? "") === String(row.strategy ?? "") &&
      String(prev.symbol_or_market ?? "") === sym &&
      String(prev.side ?? "") === String(row.side ?? "");

    if (canMerge && prev) {
      prev.repeat_count += 1;
    } else {
      out.push({ ...row, title, repeat_count: 1 });
    }
  }
  return out;
}

export type EnrichedOpenPosition = {
  strategy: string;
  lane: string;
  mode: string;
  symbol_or_market: string;
  title: string;
  side: string;
  qty: number;
  avg_price: number;
  mark_price: number;
  notional_usd: number;
  unrealized_usd: number;
  age_hours: number | null;
  mark_at?: string | null;
  mark_stale?: boolean;
  dust?: boolean;
};

const CRYPTO_MIN_QTY: Record<string, number> = { BTCUSDT: 0.00001, ETHUSDT: 0.0001 };
const CRYPTO_MIN_NOTIONAL = 5;

export function isUnsellableDust(lane: string, symbol: string, qty: number, notional: number): boolean {
  if (lane !== "CRYPTO" || !(qty > 0)) return false;
  const minQty = CRYPTO_MIN_QTY[symbol] ?? 0;
  return qty + 1e-12 < minQty || notional + 1e-9 < CRYPTO_MIN_NOTIONAL;
}

export function openPositionCount(positions: Array<{ dust?: boolean }>): number {
  return positions.filter((row) => !row.dust).length;
}

export type TrendPoint = { t: string; equity: number };

export type TrendStatus = {
  epoch_started_at: string | null;
  equity: TrendPoint[];
  drawdown: TrendPoint[];
  btc_hold: TrendPoint[];
  last_result: string;
  no_trade_reason: string;
  next_run_at: string | null;
  halt_room: number;
  daily_loss_room: number;
};

function nextDailyRun(nowMs: number): string {
  const now = new Date(nowMs);
  const today = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate(), 0, 1);
  const next = nowMs < today ? today : today + 86_400_000;
  return new Date(next).toISOString();
}

export function buildTrendStatus({
  epochStartedAt,
  nowMs,
  bankroll,
  equity,
  todayPnl,
  dailyLossLimit,
  haltDrawdown,
  snapshots,
  btcCloses,
  dailyRun,
}: {
  epochStartedAt: string | null;
  nowMs: number;
  bankroll: number;
  equity: number;
  todayPnl: number;
  dailyLossLimit: number;
  haltDrawdown: number;
  snapshots: Array<Record<string, unknown>>;
  btcCloses: Array<{ t: string; close: number }>;
  dailyRun: Record<string, unknown> | null;
}): TrendStatus {
  const epochMs = epochStartedAt ? Date.parse(epochStartedAt) : Number.NaN;
  const series = snapshots
    .filter((row) => {
      const ts = Date.parse(String(row.ts ?? ""));
      return Number.isFinite(ts) && (!Number.isFinite(epochMs) || ts >= epochMs);
    })
    .map((row) => ({
      t: String(row.ts ?? ""),
      equity: Number(row.cash ?? 0) + Number(row.mtm_value ?? 0),
    }));
  let peak = series[0]?.equity ?? equity ?? bankroll;
  const drawdown = series.map((point) => {
    peak = Math.max(peak, point.equity);
    return { t: point.t, equity: peak > 0 ? point.equity / peak - 1 : 0 };
  });
  const currentDd = drawdown.length ? Math.abs(Math.min(0, drawdown[drawdown.length - 1].equity)) : 0;
  const startEquity = series[0]?.equity ?? bankroll;
  const closes = btcCloses.filter((row) => {
    const ts = Date.parse(row.t);
    return Number.isFinite(ts) && row.close > 0 && (!Number.isFinite(epochMs) || ts >= epochMs);
  });
  const firstClose = closes[0]?.close ?? 0;
  const btcHold = firstClose > 0
    ? closes.map((row) => ({ t: row.t, equity: startEquity * (row.close / firstClose) }))
    : [];

  const detailRaw = dailyRun?.detail;
  const detail = detailRaw && typeof detailRaw === "object" ? (detailRaw as Record<string, unknown>) : {};
  const fills = Number(detail.fills ?? 0);
  const signals = Number(detail.signals ?? 0);
  let noTrade = "";
  if (Number.isFinite(epochMs) && nowMs < epochMs) {
    noTrade = "Waiting for the paper epoch to start";
  } else if (!dailyRun) {
    noTrade = "No daily run recorded yet";
  } else if (fills > 0) {
    noTrade = "";
  } else if (signals === 0) {
    noTrade = "No direction change";
  } else {
    noTrade = "Signals did not fill";
  }

  const lastResult = dailyRun ? String(dailyRun.status ?? "unknown") : "none";
  const dailyOk = Boolean(dailyRun && String(dailyRun.status) === "ok");
  const nextRun =
    Number.isFinite(epochMs) && nowMs < epochMs
      ? new Date(epochMs).toISOString()
      : dailyOk
        ? nextDailyRun(nowMs)
        : new Date(nowMs).toISOString();

  const lossUsed = Math.max(0, -todayPnl);
  return {
    epoch_started_at: epochStartedAt,
    equity: series,
    drawdown,
    btc_hold: btcHold,
    last_result: lastResult,
    no_trade_reason: noTrade,
    next_run_at: nextRun,
    halt_room: Math.max(0, haltDrawdown - currentDd),
    daily_loss_room: Math.max(0, dailyLossLimit - lossUsed),
  };
}

export function enrichOpenPositions({
  positions,
  marketQuestions,
  predYesPrices,
  cryptoMarks,
  predMarkTimes,
  nowMs = Date.now(),
}: {
  positions: Array<Record<string, unknown>>;
  marketQuestions: Map<string, string>;
  predYesPrices: Map<string, number>;
  cryptoMarks: Map<string, number>;
  predMarkTimes?: Map<string, string>;
  nowMs?: number;
}): EnrichedOpenPosition[] {
  const out: EnrichedOpenPosition[] = [];
  for (const p of positions) {
    const qty = Number(p.qty ?? 0);
    if (!(qty > 0)) continue;
    const lane = String(p.lane || "CRYPTO");
    const sym = String(p.symbol_or_market ?? "");
    const side = String(p.side || "long").toLowerCase();
    const avg = Number(p.avg_price ?? 0);

    let mark = avg;
    if (lane === "PRED") {
      const yesPx = predYesPrices.get(sym);
      if (yesPx != null && Number.isFinite(yesPx)) {
        mark = side === "no" ? 1 - yesPx : yesPx;
      }
    } else {
      const cm = cryptoMarks.get(sym);
      if (cm != null && Number.isFinite(cm) && cm > 0) {
        mark = cm;
      }
    }

    const openedIso = String(p.opened_at || p.updated_at || "");
    const openedMs = openedIso ? Date.parse(openedIso) : Number.NaN;
    const ageHours = Number.isFinite(openedMs) ? Math.max(0, (nowMs - openedMs) / 3_600_000) : null;

    out.push({
      strategy: String(p.strategy ?? ""),
      lane,
      mode: String(p.mode || "paper"),
      symbol_or_market: sym,
      title: marketQuestions.get(sym) || shortMarketLabel(sym),
      side,
      qty,
      avg_price: avg,
      mark_price: mark,
      notional_usd: mark * qty,
      unrealized_usd: (mark - avg) * qty,
      age_hours: ageHours,
      dust: isUnsellableDust(lane, sym, qty, mark * qty),
      ...(lane === "PRED" && predMarkTimes
        ? {
            mark_at: predMarkTimes.get(sym) ?? null,
            mark_stale: isStaleMark(predMarkTimes.get(sym), nowMs),
          }
        : {}),
    });
  }
  return out;
}

export type ChainHorizon = "1h" | "4h" | "24h";

export type ChainCell = {
  /** Rows with a recorded forward return. */
  n: number;
  /** Rows old enough to have been evaluated but still empty: the pair vanished or stopped updating. */
  missing: number;
  missing_rate: number;
  mean: number | null;
  median: number | null;
  /** Median after subtracting the round-trip cost. */
  net_median: number | null;
  net_median_ci: [number, number] | null;
  net_win_rate: number | null;
  net_win_ci: [number, number] | null;
  /** Net median if every vanished pair is counted as a total loss. */
  conservative_net_median: number | null;
  net_mean?: number | null;
  /** Net mean if every vanished pair is counted as a total loss. */
  conservative_net_mean?: number | null;
  /** One-sided sign-test p-value for net median > 0. */
  p_value: number | null;
  /** Survives Benjamini-Hochberg across every kind and horizon, with a positive net majority. */
  significant: boolean;
};

export type ChainKindSummary = {
  kind: string;
  total: number;
  n_1h: number;
  mean_ret_1h: number | null;
  median_ret_1h: number | null;
  win_rate_1h: number | null;
  n_4h: number;
  mean_ret_4h: number | null;
  median_ret_4h: number | null;
  win_rate_4h: number | null;
  n_24h: number;
  mean_ret_24h: number | null;
  median_ret_24h: number | null;
  win_rate_24h: number | null;
  cells: Record<ChainHorizon, ChainCell>;
};

/** Backfill only looks at a pair inside these windows, so a row older than this and empty is lost. */
const CHAIN_MATURITY_HOURS: Record<ChainHorizon, number> = { "1h": 1.5, "4h": 5, "24h": 27 };
export const CHAIN_ROUND_TRIP_COST = 0.02;
const CHAIN_HORIZONS: ChainHorizon[] = ["1h", "4h", "24h"];

export function summarizeChainSignals(
  rows: Array<Record<string, unknown>>,
  opts: { now?: number; roundTripCost?: number } = {},
): ChainKindSummary[] {
  const now = opts.now ?? Date.now();
  const cost = opts.roundTripCost ?? CHAIN_ROUND_TRIP_COST;
  const buckets = new Map<string, Array<Record<string, unknown>>>();
  for (const r of rows) {
    const kind = String(r.kind || "");
    if (!kind) continue;
    const list = buckets.get(kind) ?? [];
    list.push(r);
    buckets.set(kind, list);
  }

  const horizonMs: Record<ChainHorizon, number> = {
    "1h": 3600_000,
    "4h": 4 * 3600_000,
    "24h": 24 * 3600_000,
  };
  const nonOverlapping = (items: Array<Record<string, unknown>>, h: ChainHorizon) => {
    const sorted = [...items].sort(
      (a, b) =>
        Date.parse(String(a.created_at ?? "")) - Date.parse(String(b.created_at ?? "")) ||
        Number(a.id ?? 0) - Number(b.id ?? 0),
    );
    const until = new Map<string, number>();
    const kept: Array<Record<string, unknown>> = [];
    for (const x of sorted) {
      const pair = String(x.pair_address ?? "");
      const t = Date.parse(String(x.created_at ?? ""));
      if (!pair || !Number.isFinite(t)) {
        kept.push(x);
        continue;
      }
      const key = `${String(x.chain_id ?? "")}:${pair}:${String(x.kind ?? "")}`;
      const end = until.get(key);
      if (end != null && t < end) continue;
      until.set(key, t + horizonMs[h]);
      kept.push(x);
    }
    return kept;
  };

  const cell = (items: Array<Record<string, unknown>>, h: ChainHorizon) => {
    const col = `ret_${h}`;
    const maturity = CHAIN_MATURITY_HOURS[h] * 3600_000;
    const vals: number[] = [];
    let missing = 0;
    for (const x of items) {
      if (x[col] != null) {
        const v = Number(x[col]);
        if (Number.isFinite(v)) vals.push(v);
        continue;
      }
      const created = Date.parse(String(x.created_at ?? ""));
      if (Number.isFinite(created) && now - created >= maturity) missing += 1;
    }
    const n = vals.length;
    const net = vals.map((v) => v - cost);
    const positives = net.filter((v) => v > 0).length;
    const negatives = net.filter((v) => v < 0).length;
    const conservative = n + missing > 0 ? medianOf([...net, ...Array(missing).fill(-1)]) : null;
    const out: ChainCell = {
      n,
      missing,
      missing_rate: n + missing > 0 ? missing / (n + missing) : 0,
      mean: n ? vals.reduce((a, b) => a + b, 0) / n : null,
      median: n ? medianOf(vals) : null,
      net_median: n ? medianOf(net) : null,
      net_median_ci: n ? medianCi(net) : null,
      net_win_rate: n ? positives / n : null,
      net_win_ci: wilsonCi(positives, n),
      conservative_net_median: conservative,
      net_mean: n ? net.reduce((a, b) => a + b, 0) / n : null,
      conservative_net_mean:
        n + missing > 0 ? (net.reduce((a, b) => a + b, 0) - missing) / (n + missing) : null,
      p_value: n ? signTestPValueGreater(positives, negatives) : null,
      significant: false,
    };
    return out;
  };

  const out: ChainKindSummary[] = [];
  for (const [kind, items] of buckets.entries()) {
    const selected = {
      "1h": nonOverlapping(items, "1h"),
      "4h": nonOverlapping(items, "4h"),
      "24h": nonOverlapping(items, "24h"),
    };
    const cells = {
      "1h": cell(selected["1h"], "1h"),
      "4h": cell(selected["4h"], "4h"),
      "24h": cell(selected["24h"], "24h"),
    } satisfies Record<ChainHorizon, ChainCell>;
    out.push({
      kind,
      total: items.length,
      n_1h: cells["1h"].n,
      mean_ret_1h: cells["1h"].mean,
      median_ret_1h: cells["1h"].median,
      win_rate_1h: winRate(selected["1h"], "ret_1h"),
      n_4h: cells["4h"].n,
      mean_ret_4h: cells["4h"].mean,
      median_ret_4h: cells["4h"].median,
      win_rate_4h: winRate(selected["4h"], "ret_4h"),
      n_24h: cells["24h"].n,
      mean_ret_24h: cells["24h"].mean,
      median_ret_24h: cells["24h"].median,
      win_rate_24h: winRate(selected["24h"], "ret_24h"),
      cells,
    });
  }

  // Twelve cells are twelve chances to find a "winner" by luck: control the false discovery rate.
  const flat: ChainCell[] = [];
  for (const s of out) for (const h of CHAIN_HORIZONS) if (s.cells[h].p_value != null) flat.push(s.cells[h]);
  const keep = benjaminiHochberg(flat.map((c) => c.p_value as number));
  flat.forEach((c, i) => {
    c.significant = keep[i] && (c.net_median ?? 0) > 0;
  });

  out.sort((a, b) => b.total - a.total);
  return out;
}

function winRate(items: Array<Record<string, unknown>>, col: string): number | null {
  let n = 0;
  let wins = 0;
  for (const x of items) {
    if (x[col] == null) continue;
    const v = Number(x[col]);
    if (!Number.isFinite(v)) continue;
    n += 1;
    if (v > 0) wins += 1;
  }
  return n ? wins / n : null;
}

export type EvidenceRow = {
  market_id: string;
  p: number;
  m: number;
  yes: boolean;
  brier_ai: number;
  brier_market: number;
  created_at: string;
  spread?: number | null;
  fee_rate?: number;
};

/** Settled forecasts from one prompt version and model, oldest first. */
export function evidenceRows(
  raw: Array<Record<string, unknown>>,
  arm: { prompt_version: string; model: string } | null,
): EvidenceRow[] {
  if (!arm) return [];
  const out: EvidenceRow[] = [];
  for (const r of dedupeOutcomes(raw)) {
    const fc = (Array.isArray(r.forecasts) ? r.forecasts[0] : r.forecasts) as
      | Record<string, unknown>
      | null
      | undefined;
    if (!fc) continue;
    const rowArm = calibrationArm(fc);
    if (rowArm.version !== arm.prompt_version || rowArm.model !== arm.model) continue;
    const outcome = String(r.outcome ?? "").toLowerCase();
    const p = Number(fc.p);
    const m = Number(fc.m);
    const ai = Number(r.brier_ai);
    const mkt = Number(r.brier_market);
    if ((outcome !== "yes" && outcome !== "no") || ![p, m, ai, mkt].every(Number.isFinite)) continue;
    out.push({
      market_id: String(r.market_id ?? ""),
      p,
      m,
      yes: outcome === "yes",
      brier_ai: ai,
      brier_market: mkt,
      created_at: String(r.created_at ?? ""),
      spread: forecastSpread(fc),
      fee_rate: forecastFeeRate(fc),
    });
  }
  return out.sort((a, b) => a.created_at.localeCompare(b.created_at));
}

function forecastSpread(fc: Record<string, unknown>): number | null {
  const snap = (Array.isArray(fc.market_snapshots) ? fc.market_snapshots[0] : fc.market_snapshots) as
    | Record<string, unknown>
    | null
    | undefined;
  const cand = (Array.isArray(fc.candidates) ? fc.candidates[0] : fc.candidates) as
    | Record<string, unknown>
    | null
    | undefined;
  const raw = snap?.spread ?? cand?.spread ?? fc.spread;
  if (raw == null) return null;
  const v = Number(raw);
  return Number.isFinite(v) && v >= 0 ? v : null;
}

export type ShadowReturns = {
  n: number;
  wins: number;
  stake_usd: number;
  pnl_usd: number;
  total_return: number | null;
  mean_return: number | null;
  ci_low: number | null;
  ci_high: number | null;
  min_edge: number;
};

/** Equal-stake YES trades the forecasts would have made. Research only; never written as orders. */
export function shadowReturns(rows: EvidenceRow[], minEdge = 0.08): ShadowReturns {
  const stake = 10;
  const returns: number[] = [];
  let wins = 0;
  for (const r of rows) {
    if (!(r.m > 0 && r.m < 1)) continue;
    const entry = shadowEntry(r.m, r.spread, r.fee_rate ?? CONSERVATIVE_POLYMARKET_RATE);
    if (entry >= 1) continue;
    if (r.p - entry < minEdge - 1e-12) continue;
    returns.push((r.yes ? 1 : 0) / entry - 1);
    if (r.yes) wins += 1;
  }
  const n = returns.length;
  const sum = returns.reduce((a, b) => a + b, 0);
  let ciLow: number | null = null;
  let ciHigh: number | null = null;
  if (n > 1) {
    const rand = seededRandom(DEFAULT_SEED);
    const draws: number[] = [];
    for (let i = 0; i < 500; i++) {
      let s = 0;
      for (let j = 0; j < n; j++) s += returns[Math.floor(rand() * n)];
      draws.push(s / n);
    }
    draws.sort((a, b) => a - b);
    ciLow = draws[Math.floor(0.025 * (draws.length - 1))];
    ciHigh = draws[Math.ceil(0.975 * (draws.length - 1))];
  }
  return {
    n,
    wins,
    stake_usd: stake,
    pnl_usd: sum * stake,
    total_return: n ? sum / n : null,
    mean_return: n ? sum / n : null,
    ci_low: ciLow,
    ci_high: ciHigh,
    min_edge: minEdge,
  };
}

export type ReliabilityBucket = {
  lo: number;
  hi: number;
  n: number;
  mean_p: number | null;
  hit_rate: number | null;
};

export function reliabilityBuckets(probs: number[], outcomes: boolean[], bins = 10): ReliabilityBucket[] {
  const acc = Array.from({ length: bins }, () => ({ n: 0, sumP: 0, hits: 0 }));
  probs.forEach((p, i) => {
    const idx = Math.min(bins - 1, Math.max(0, Math.floor(p * bins)));
    acc[idx].n += 1;
    acc[idx].sumP += p;
    if (outcomes[i]) acc[idx].hits += 1;
  });
  return acc.map((b, i) => ({
    lo: i / bins,
    hi: (i + 1) / bins,
    n: b.n,
    mean_p: b.n ? b.sumP / b.n : null,
    hit_rate: b.n ? b.hits / b.n : null,
  }));
}

export type SkillPoint = {
  week: string;
  n: number;
  skill: number;
  ci_low: number | null;
  ci_high: number | null;
};

function weekStart(isoTs: string): string {
  const d = new Date(isoTs);
  if (Number.isNaN(d.getTime())) return "";
  const day = (d.getUTCDay() + 6) % 7;
  d.setUTCDate(d.getUTCDate() - day);
  return d.toISOString().slice(0, 10);
}

function skillOf(ai: number[], mkt: number[]): number {
  const a = ai.reduce((s, v) => s + v, 0);
  const m = mkt.reduce((s, v) => s + v, 0);
  return m > 1e-12 ? 1 - a / m : 0;
}

/** Cumulative skill at the end of each settlement week (Monday-based, UTC). */
export function skillSeries(rows: EvidenceRow[], resamples = 300): SkillPoint[] {
  const out: SkillPoint[] = [];
  const ai: number[] = [];
  const mkt: number[] = [];
  let current = "";
  const flush = () => {
    if (!current || !ai.length) return;
    const ci = skillCi(ai, mkt, { resamples });
    out.push({
      week: current,
      n: ai.length,
      skill: skillOf(ai, mkt),
      ci_low: ci ? ci[0] : null,
      ci_high: ci ? ci[1] : null,
    });
  };
  for (const r of rows) {
    const wk = weekStart(r.created_at);
    if (!wk) continue;
    if (wk !== current) {
      flush();
      current = wk;
    }
    ai.push(r.brier_ai);
    mkt.push(r.brier_market);
  }
  flush();
  return out;
}

export type DivergenceSummary = {
  threshold: number;
  n: number;
  brier_ai: number | null;
  brier_market: number | null;
  skill: number | null;
  ci_low: number | null;
  ci_high: number | null;
};

/** Skill on the forecasts that disagreed with the market by at least `threshold`. */
export function divergenceSkill(rows: EvidenceRow[], threshold = 0.1): DivergenceSummary {
  const picked = rows.filter((r) => Math.abs(r.p - r.m) >= threshold - 1e-12);
  if (!picked.length) {
    return { threshold, n: 0, brier_ai: null, brier_market: null, skill: null, ci_low: null, ci_high: null };
  }
  const ai = picked.map((r) => r.brier_ai);
  const mkt = picked.map((r) => r.brier_market);
  const ci = skillCi(ai, mkt);
  return {
    threshold,
    n: picked.length,
    brier_ai: ai.reduce((s, v) => s + v, 0) / ai.length,
    brier_market: mkt.reduce((s, v) => s + v, 0) / mkt.length,
    skill: skillOf(ai, mkt),
    ci_low: ci ? ci[0] : null,
    ci_high: ci ? ci[1] : null,
  };
}

export function buildEvidence(rows: EvidenceRow[]) {
  return {
    n: rows.length,
    reliability: {
      ai: reliabilityBuckets(
        rows.map((r) => r.p),
        rows.map((r) => r.yes),
      ),
      market: reliabilityBuckets(
        rows.map((r) => r.m),
        rows.map((r) => r.yes),
      ),
    },
    skill_series: skillSeries(rows),
    divergence: divergenceSkill(rows),
  };
}

/** Forecast-only strategies never place orders, so their activity is the newest forecast. */
export const FORECAST_ONLY_STRATEGIES = ["polymarket_prob"];

export function lastActivityByStrategy(
  orders: Array<Record<string, unknown>>,
  latestForecastAt: string | null,
): Map<string, string> {
  const out = new Map<string, string>();
  for (const row of orders) {
    const strategy = String(row.strategy ?? "");
    const at = row.created_at ? String(row.created_at) : "";
    if (!strategy || !at) continue;
    const prev = out.get(strategy);
    if (!prev || at > prev) out.set(strategy, at);
  }
  if (latestForecastAt) {
    for (const strategy of FORECAST_ONLY_STRATEGIES) {
      const prev = out.get(strategy);
      if (!prev || latestForecastAt > prev) out.set(strategy, latestForecastAt);
    }
  }
  return out;
}

export type DeskAlert = {
  id: string;
  level: "bad" | "warn" | "info";
  lane: string;
  title: string;
  detail: string;
};

export function buildDeskAlerts({
  controls,
  openPositions,
  predCalibration,
  heartbeats,
  orders,
}: {
  controls: Array<Record<string, unknown>>;
  openPositions: Array<Record<string, unknown>>;
  predCalibration: PredCalibrationSummary;
  heartbeats: Record<string, { health: string; age_min: number | null; error: string | null }>;
  orders?: Array<Record<string, unknown>>;
}): DeskAlert[] {
  const alerts: DeskAlert[] = [];

  const newestOrders = [...(orders ?? [])].sort(
    (a, b) => Date.parse(String(b.created_at ?? "")) - Date.parse(String(a.created_at ?? "")),
  );
  for (const p of openPositions) {
    const latest = newestOrders.find(
      (o) =>
        String(o.strategy) === p.strategy &&
        String(o.symbol_or_market) === p.symbol_or_market &&
        (o.mode == null || String(o.mode) === p.mode),
    );
    if (latest && latest.side === "sell" && latest.status === "rejected") {
      alerts.push({
        id: `exit:${p.strategy}:${p.symbol_or_market}`,
        level: "bad",
        lane: String(p.lane),
        title: `Sell rejected · ${String(p.title)}`,
        detail: `${String(p.strategy).replace(/_paper$/, "")} tried to exit but the order was rejected (${String(latest.reject_reason || "unknown")}). The position is still open.`,
      });
    }
  }

  const stale = openPositions.filter((p) => p.mark_stale);
  if (stale.length > 0) {
    alerts.push({
      id: "marks:stale",
      level: "warn",
      lane: "PRED",
      title: `${stale.length} ${stale.length === 1 ? "position has" : "positions have"} a stale price`,
      detail: `Equity uses the last available price for: ${stale.map((p) => p.title).join("; ")}`,
    });
  }

  for (const ctrl of controls) {
    const strat = String(ctrl.strategy ?? "");
    const lane = String(ctrl.lane || "CRYPTO");
    if (ctrl.halted) {
      const reason = String(ctrl.halt_reason || "manual");
      alerts.push({
        id: `halt:${strat}`,
        level: reason === "kill" ? "bad" : "warn",
        lane,
        title: `${strat} halted (${reason})`,
        detail:
          reason === "daily_loss_limit"
            ? "New entries paused; live halts auto-clear at 00:00 UTC or via /resume."
            : "Strategy paused; resume from Strategies / Telegram when ready.",
      });
    }
    const maxOpen = Number(ctrl.max_open_positions ?? 0);
    if (maxOpen > 0) {
      const openCount = openPositions.filter((p) => String(p.strategy ?? "") === strat).length;
      if (openCount >= maxOpen) {
        alerts.push({
          id: `cap:${strat}`,
          level: "info",
          lane,
          title: `${strat} at position cap (${openCount}/${maxOpen})`,
          detail: "New signals in this strategy will queue behind existing open risk.",
        });
      }
    }
  }

  if (predCalibration.status === "blocked_negative_skill") {
    alerts.push({
      id: "pred:calibration_gate",
      level: "warn",
      lane: "PRED",
      title: `PRED calibration gate active · shrinkage weight 0%`,
      detail: `AI Brier ${predCalibration.brier_ai?.toFixed(3)} trails market ${predCalibration.brier_market?.toFixed(3)} (n=${predCalibration.n}). Orders paused automatically while scan keeps collecting forecasts.`,
    });
  } else if (predCalibration.status === "blocked_uncertain") {
    const lo = predCalibration.skill_ci_low;
    alerts.push({
      id: "pred:calibration_gate",
      level: "warn",
      lane: "PRED",
      title: `PRED calibration gate active · edge not statistically clear`,
      detail: `AI skill is positive but its 95% interval reaches ${lo == null ? "below zero" : `${(lo * 100).toFixed(1)}%`} (n=${predCalibration.n}). Orders stay paused until the interval clears zero.`,
    });
  }

  for (const [name, hb] of Object.entries(heartbeats)) {
    if (hb.health === "bad" || hb.health === "warn") {
      alerts.push({
        id: `job:${name}`,
        level: hb.health === "bad" ? "bad" : "warn",
        lane: "SYS",
        title: `Job ${name} is ${hb.health === "bad" ? "failing" : "stale"}`,
        detail: hb.error
          ? hb.error.slice(0, 140)
          : `Last heartbeat ${hb.age_min != null ? `${Math.round(hb.age_min)}m ago` : "missing"}.`,
      });
    }
  }

  return alerts;
}
