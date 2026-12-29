import type { Heartbeat, OverviewResponse, PromotionRow } from "../api";

export type Tone = "ok" | "warn" | "bad" | "muted";
export type Verdict = { tone: Tone; text: string };

type PredEdge = NonNullable<OverviewResponse["ai_edge"]>["pred"];
export type PredVerdictInput = Pick<
  PredEdge,
  "n" | "skill" | "skill_ci_low" | "skill_ci_high" | "shrinkage_w" | "status"
>;

const IDLE_AFTER_MS = 7 * 86_400_000;

function pct(x: number | null | undefined, digits = 1): string {
  return `${(Math.abs(x ?? 0) * 100).toFixed(digits)}%`;
}

function signedPct(x: number, digits = 1): string {
  return `${x < 0 ? "-" : ""}${(Math.abs(x) * 100).toFixed(digits)}%`;
}

export function predVerdict(pred: PredVerdictInput | null | undefined, minSamples: number): Verdict {
  if (!pred || pred.n === 0) {
    return { tone: "muted", text: `Collecting — 0/${minSamples} settled, too early to judge` };
  }
  switch (pred.status) {
    case "blocked_negative_skill":
      return {
        tone: "bad",
        text: `No edge — AI is ${pct(pred.skill)} worse than the market. New orders paused.`,
      };
    case "blocked_uncertain":
      return {
        tone: "warn",
        text: `Not proven — AI is ${pct(pred.skill)} better, but the 95% range still includes zero. New orders paused.`,
      };
    case "blocked_unprofitable":
      return {
        tone: "warn",
        text: "Not profitable — hypothetical trades lose money after costs. New orders paused.",
      };
    case "calibrated":
      return {
        tone: "ok",
        text:
          `Edge — AI is ${pct(pred.skill)} better (95% range ${signedPct(pred.skill_ci_low ?? 0)} to ` +
          `${signedPct(pred.skill_ci_high ?? 0)}). Trading at ${Math.round(pred.shrinkage_w * 100)}% weight.`,
      };
    default:
      return {
        tone: "muted",
        text: `Collecting — ${pred.n}/${minSamples} settled, too early to judge`,
      };
  }
}

/** Who priced a forecast, from its prompt version: an LLM (with or without the price) or a model. */
export function sourceLabel(version: string | null | undefined, short = false): string {
  const v = String(version ?? "");
  if (!v || v === "unknown") return short ? "—" : "Untagged";
  if (v.endsWith("-nonews")) {
    return v.includes("-blind") ? "LLM blind, no news" : "LLM, no news";
  }
  if (v.endsWith("-blind")) return short ? "LLM blind" : "LLM, blind to price";
  if (v.startsWith("qv")) return short ? "model" : "Volatility model";
  return short ? "LLM" : "LLM, sees price";
}

/** Short label for a calibration bucket's gate status (category or pricing source). */
export function skillStatusLabel(status: string, n: number, minN = 10): Verdict {
  if (n < minN || status === "cold_start") return { tone: "muted", text: "Too few" };
  if (status === "blocked_negative_skill") return { tone: "bad", text: "No edge" };
  if (status === "blocked_uncertain") return { tone: "warn", text: "Not proven" };
  if (status === "blocked_unprofitable") return { tone: "warn", text: "Unprofitable" };
  if (status === "calibrated") return { tone: "ok", text: "Edge" };
  return { tone: "muted", text: status };
}

export type StageName = "Live" | "Edge, waiting" | "Idle" | "No edge" | "Collecting";
export type Stage = { stage: StageName; tone: Tone; reason: string };

export function strategyStage(row: PromotionRow, now = Date.now()): Stage {
  const halted = row.halted ? " · halted" : "";
  if (row.stage === "LIVE") {
    return {
      stage: "Live",
      tone: row.halted ? "bad" : "ok",
      reason: row.halted ? "Live but halted, reduce-only" : "Trading real money",
    };
  }
  if (row.stage === "READY") {
    return { stage: "Edge, waiting", tone: "ok", reason: `${row.paper_evaluation?.reason ?? "Gate passed; switch to live by CLI"}${halted}` };
  }
  if (row.paper_evaluation) {
    const p = row.paper_evaluation;
    return {
      stage: p.collecting ? "Collecting" : "No edge",
      tone: p.collecting ? "muted" : "bad",
      reason: `${p.reason}${halted}`,
    };
  }
  const last = row.last_activity_at ? Date.parse(row.last_activity_at) : Number.NaN;
  if (!Number.isFinite(last) || now - last > IDLE_AFTER_MS) {
    return { stage: "Idle", tone: "muted", reason: `No orders or forecasts in 7 days${halted}` };
  }
  const sampleLabel = row.lane === "CRYPTO" ? "backtest trades" : "samples";
  if (row.samples >= row.min_samples) {
    const ddOver =
      row.max_drawdown_pct != null && row.max_drawdown_pct > row.limit_drawdown_pct
        ? `drawdown ${row.max_drawdown_pct.toFixed(1)}% over ${row.limit_drawdown_pct}% limit`
        : null;
    if (!row.edge_ok || ddOver) {
      return {
        stage: "No edge",
        tone: "bad",
        reason: `${row.samples}/${row.min_samples} ${sampleLabel}, ${ddOver ?? "no edge after costs"}${halted}`,
      };
    }
  }
  return {
    stage: "Collecting",
    tone: "muted",
    reason: `${row.samples}/${row.min_samples} ${sampleLabel}${halted}`,
  };
}

export type Heartbeats = OverviewResponse["heartbeats"];
export type SystemVerdict = Verdict & { short: string };

const HEALTH_RANK: Record<Heartbeat["health"], number> = { ok: 0, off: 1, warn: 2, bad: 3 };

export function fmtAgeMin(min: number | null | undefined): string {
  if (min == null || !Number.isFinite(min)) return "—";
  if (min < 1) return "<1m";
  if (min < 60) return `${Math.round(min)}m`;
  if (min < 48 * 60) return `${Math.round(min / 60)}h`;
  return `${Math.round(min / 1440)}d`;
}

function firstLine(s: string | null | undefined): string {
  return String(s ?? "").split("\n")[0].trim();
}

export function systemVerdict(heartbeats: Heartbeats | null | undefined): SystemVerdict {
  if (!heartbeats) return { tone: "muted", text: "Loading…", short: "loading" };
  const jobs = Object.entries(heartbeats) as Array<[string, Heartbeat]>;
  let worst: [string, Heartbeat] | null = null;
  for (const entry of jobs) {
    if (!worst || HEALTH_RANK[entry[1].health] > HEALTH_RANK[worst[1].health]) worst = entry;
  }
  if (!worst || worst[1].health === "ok") {
    return { tone: "ok", text: "All jobs on schedule", short: "all jobs ok" };
  }
  const [name, hb] = worst;
  if (hb.health === "off") {
    return { tone: "warn", text: `${name} has never run`, short: `${name} never ran` };
  }
  const err = firstLine(hb.error);
  if (hb.health === "bad") {
    return {
      tone: "bad",
      text: `${name} failed ${fmtAgeMin(hb.age_min)} ago${err ? `: ${err}` : ""}`,
      short: `${name} failed`,
    };
  }
  return {
    tone: "warn",
    text: `${name} has not run for ${fmtAgeMin(hb.age_min)}${err ? `: ${err}` : ""}`,
    short: `${name} late ${fmtAgeMin(hb.age_min)}`,
  };
}

/** One-line "why" for an order, from the signal metadata the runner stored with it. */
export function orderReason(order: Record<string, unknown>): string {
  const sig = (order.signal_json && typeof order.signal_json === "object"
    ? order.signal_json
    : {}) as Record<string, unknown>;
  const p = Number(sig.p);
  const m = Number(sig.m);
  if (Number.isFinite(p) && Number.isFinite(m)) {
    const edge = p - m;
    return `AI ${p.toFixed(2)} vs market ${m.toFixed(2)} · edge ${edge >= 0 ? "+" : ""}${edge.toFixed(2)}`;
  }
  const strategy = String(order.strategy ?? "");
  if (order.lane === "PRED" || strategy.startsWith("pred") || strategy.startsWith("polymarket")) {
    return "No forecast stored with this order";
  }
  const side = String(order.side ?? "");
  if (order.data_flag === "legacy_reset" || sig.paper_reset === true) return "Paper epoch reset";
  if (side === "buy") return "Trend signal: go long";
  if (side === "sell") return "Trend signal: exit to cash";
  return side || "—";
}

export type MoneyTotal = { equity_usd: number; today_pnl_usd: number; bankroll_usd?: number };

function usd(v: number): string {
  return `$${Math.abs(v).toFixed(2)}`;
}

export function fmtReturn(pnl: number, base: number | null | undefined): string {
  if (base == null || base <= 0) return "—";
  const r = pnl / base;
  return `${r > 0 ? "+" : r < 0 ? "-" : ""}${(Math.abs(r) * 100).toFixed(2)}%`;
}

export function moneyVerdict(total: MoneyTotal | null | undefined, nPositions: number): Verdict {
  if (!total) return { tone: "muted", text: "Loading…" };
  const today = total.today_pnl_usd;
  const sign = today > 0 ? "+" : today < 0 ? "-" : "";
  let account = "";
  if (total.bankroll_usd != null && total.bankroll_usd > 0) {
    const net = total.equity_usd - total.bankroll_usd;
    account = `${net > 0 ? "+" : net < 0 ? "-" : ""}${usd(net)} paper P&L (${fmtReturn(net, total.bankroll_usd)}) · `;
  }
  return {
    tone: today > 0 ? "ok" : today < 0 ? "bad" : "muted",
    text:
      `${usd(total.equity_usd)} equity · ${account}${sign}${usd(today)} today · ` +
      `${nPositions} open position${nPositions === 1 ? "" : "s"}`,
  };
}
