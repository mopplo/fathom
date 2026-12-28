import type { StrategyEquitySummary } from "./board.ts";

export const PRED_MARK_STALE_MIN = 150;

export type PredMark = { price: number; at: string };

export function latestPredMarks(
  snapshots: Array<Record<string, unknown>>,
  candidates: Array<Record<string, unknown>>,
): Map<string, PredMark> {
  const out = new Map<string, PredMark>();
  const add = (rows: Array<Record<string, unknown>>, timeKey: string) => {
    for (const row of rows) {
      if (row.yes_price == null || row[timeKey] == null) continue;
      const price = Number(row.yes_price);
      const at = String(row[timeKey]);
      if (!Number.isFinite(price) || !Number.isFinite(Date.parse(at))) continue;
      const mid = String(row.market_id ?? "");
      const prev = out.get(mid);
      if (!prev || Date.parse(at) > Date.parse(prev.at)) out.set(mid, { price, at });
    }
  };
  add(snapshots, "captured_at");
  add(candidates, "created_at");
  return out;
}

export function isStaleMark(at: string | null | undefined, nowMs = Date.now()): boolean {
  if (!at) return true;
  const t = Date.parse(at);
  return !Number.isFinite(t) || nowMs - t > PRED_MARK_STALE_MIN * 60_000;
}

/** Recompute current PRED equity from the same marks shown on each open position. */
export function revaluePredPortfolio(
  summaries: Record<string, StrategyEquitySummary>,
  positions: Array<Record<string, unknown>>,
  marks: Map<string, PredMark>,
): void {
  for (const s of Object.values(summaries)) {
    if (s.lane !== "PRED") continue;
    const rows = positions.filter(
      (p) => String(p.strategy) === s.strategy && String(p.mode ?? s.mode) === s.mode,
    );
    let cash = s.bankroll_usd;
    let mtm = 0;
    let realized = 0;
    let unrealized = 0;
    for (const p of rows) {
      const r = Number(p.realized_pnl_usd ?? 0);
      realized += r;
      cash += r;
      const qty = Number(p.qty ?? 0);
      if (!(qty > 0)) continue;
      const avg = Number(p.avg_price ?? 0);
      const found = marks.get(String(p.symbol_or_market ?? ""));
      let mark = avg;
      if (found) {
        mark = String(p.side ?? "").toLowerCase() === "no" ? 1 - found.price : found.price;
      }
      cash -= qty * avg;
      mtm += qty * mark;
      unrealized += (mark - avg) * qty;
    }
    if (rows.length === 0) continue;
    const equity = cash + mtm;
    s.today_pnl_usd += equity - s.equity_usd;
    s.equity_usd = equity;
    s.realized_usd = realized;
    s.unrealized_usd = unrealized;
  }
}

type Db = {
  from: (table: string) => any; // eslint-disable-line @typescript-eslint/no-explicit-any
};

export async function loadPredMarks(
  db: Db,
  positions: Array<Record<string, unknown>>,
): Promise<Map<string, PredMark>> {
  const ids = [
    ...new Set(
      positions
        .filter((p) => Number(p.qty ?? 0) > 0 && String(p.lane) === "PRED")
        .map((p) => String(p.symbol_or_market)),
    ),
  ];
  if (ids.length === 0) return new Map();
  const snaps: Array<Record<string, unknown>> = [];
  const cands: Array<Record<string, unknown>> = [];
  // One query per market so a frequently scanned market cannot crowd out another.
  await Promise.all(
    ids.map(async (id) => {
      const [s, c] = await Promise.all([
        db
          .from("market_snapshots")
          .select("market_id,yes_price,captured_at")
          .eq("venue", "polymarket")
          .eq("market_id", id)
          .not("yes_price", "is", null)
          .order("captured_at", { ascending: false })
          .limit(1),
        db
          .from("candidates")
          .select("market_id,yes_price,created_at")
          .eq("venue", "polymarket")
          .eq("market_id", id)
          .not("yes_price", "is", null)
          .order("created_at", { ascending: false })
          .limit(1),
      ]);
      snaps.push(...(s.data ?? []));
      cands.push(...(c.data ?? []));
    }),
  );
  return latestPredMarks(snaps, cands);
}
