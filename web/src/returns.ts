import type { supabase } from "./db";

type Row = Record<string, unknown>;

/** Fetch every row, past Supabase's default 1,000-row response limit. */
export async function fetchAllRows(
  db: ReturnType<typeof supabase>,
  table: string,
  select: string,
): Promise<{ data: any[]; error: { message: string } | null }> {
  const size = 1000;
  const data: any[] = [];
  for (let from = 0; ; from += size) {
    const res = await db
      .from(table)
      .select(select)
      .order("id", { ascending: true })
      .range(from, from + size - 1);
    if (res.error) return { data, error: res.error };
    const page = (res.data ?? []) as any[];
    data.push(...page);
    if (page.length < size) break;
  }
  return { data, error: null };
}

function one(v: unknown): Row | null {
  if (Array.isArray(v)) return (v[0] as Row | undefined) ?? null;
  return v && typeof v === "object" ? (v as Row) : null;
}

/** Cumulative cost of buy fills, including entry fees, per strategy and mode. */
export function cumulativeInvested(
  fills: Row[],
  strategies: Array<{ strategy: string; mode: string }>,
): Record<string, number> {
  const out: Record<string, number> = {};
  const modes = new Map(strategies.map((s) => [s.strategy, s.mode]));
  for (const s of strategies) out[s.strategy] = 0;
  for (const f of fills) {
    const o = one(f.exec_orders);
    const side = String(f.side || o?.side || "").toLowerCase();
    if (side !== "buy") continue;
    const strategy = String(f.strategy || o?.strategy || "");
    if (!modes.has(strategy)) continue;
    if (f.mode && String(f.mode) !== modes.get(strategy)) continue;
    const cost = Number(f.price ?? 0) * Number(f.qty ?? 0) + Number(f.fee_usd ?? 0);
    if (Number.isFinite(cost)) out[strategy] += cost;
  }
  return out;
}

export function returnRatio(pnl: number, base: number | null | undefined): number | null {
  return base != null && base > 0 ? pnl / base : null;
}

const CATEGORIES = new Set(["sports", "crypto", "economics", "tech", "politics", "culture", "other"]);

export function normalizeCategory(value: unknown): string | null {
  const v = String(value ?? "").trim().toLowerCase();
  if (!v) return null;
  return CATEGORIES.has(v) ? v : "other";
}

export type PaperEvaluation = {
  ready: boolean;
  collecting: boolean;
  days: number;
  closed: number;
  return_pct: number | null;
  benchmark_pct: number | null;
  reason: string;
  median_deviation?: number | null;
  checks?: Array<{ id: string; ok: boolean; label: string; value: string }>;
  evaluated_at?: string | null;
};

export function cryptoPaperStats(fills: Row[], strategy: string) {
  const holdings = new Map<string, number>();
  let closed = 0;
  let first: number | null = null;
  const rows = fills
    .filter((f) => {
      const o = one(f.exec_orders);
      return String(f.mode ?? "paper") === "paper" && String(f.strategy || o?.strategy || "") === strategy;
    })
    .sort(
      (a, b) =>
        Date.parse(String(a.created_at)) - Date.parse(String(b.created_at)) ||
        Number(a.id ?? 0) - Number(b.id ?? 0),
    );
  for (const f of rows) {
    const o = one(f.exec_orders);
    const symbol = String(f.symbol_or_market || o?.symbol_or_market || "");
    const side = String(f.side || o?.side || "").toLowerCase();
    const qty = Number(f.qty ?? 0);
    const t = Date.parse(String(f.created_at ?? ""));
    if (Number.isFinite(t) && (first == null || t < first)) first = t;
    const held = holdings.get(symbol) ?? 0;
    if (side === "buy") holdings.set(symbol, held + qty);
    if (side === "sell" && held > 0) {
      const left = held - qty;
      if (left <= Math.max(1e-10, held * 1e-8)) {
        closed += 1;
        holdings.set(symbol, 0);
      } else {
        holdings.set(symbol, left);
      }
    }
  }
  return { closed, first: first as number | null };
}

export function evaluateCryptoPaper(input: {
  strategy: string;
  start: number | null;
  closed: number;
  equity: number;
  bankroll: number;
  benchmark: number | null;
  now?: number;
  gate?: Record<string, any> | null;
  gateUpdatedAt?: string | null;
}): PaperEvaluation {
  const now = input.now ?? Date.now();
  const days = input.start == null ? 0 : Math.max(0, Math.floor((now - input.start) / 86_400_000));
  const ret = returnRatio(input.equity - input.bankroll, input.bankroll);
  const base: PaperEvaluation = {
    ready: false,
    collecting: true,
    days,
    closed: input.closed,
    return_pct: ret == null ? null : ret * 100,
    benchmark_pct: input.benchmark == null ? null : input.benchmark * 100,
    reason: "Waiting for the runner to evaluate live readiness",
  };
  if (input.strategy === "cex_ma_paper") {
    return { ...base, reason: "Exit only; closing existing paper positions" };
  }
  const gate = input.gate;
  if (!gate) return base;
  const updated = Date.parse(String(input.gateUpdatedAt ?? gate.evaluated_at ?? ""));
  const result: PaperEvaluation = {
    ...base,
    ready: gate.ready === true,
    collecting: gate.collecting === true,
    days: Number(gate.days ?? 0),
    closed: Number(gate.closed ?? 0),
    reason: String(gate.message ?? gate.reason ?? "Live readiness unavailable"),
    median_deviation: gate.median_deviation == null ? null : Number(gate.median_deviation),
    checks: Array.isArray(gate.checks) ? gate.checks : [],
    evaluated_at: gate.evaluated_at ?? input.gateUpdatedAt ?? null,
  };
  if (!Number.isFinite(updated) || now - updated > 6 * 3600_000) {
    return {
      ...result,
      ready: false,
      collecting: true,
      reason: "Live readiness evaluation is out of date; waiting for the runner",
    };
  }
  return result;
}
