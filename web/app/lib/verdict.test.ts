import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { Heartbeat, PromotionRow } from "../api.ts";
import {
  moneyVerdict,
  orderReason,
  predVerdict,
  skillStatusLabel,
  sourceLabel,
  strategyStage,
  systemVerdict,
} from "./verdict.ts";

const NOW = Date.parse("2026-12-24T12:00:00Z");
const HOUR = 3_600_000;

function promo(over: Partial<PromotionRow> = {}): PromotionRow {
  return {
    strategy: "pred_edge_paper",
    lane: "PRED",
    mode: "paper",
    halted: false,
    samples: 37,
    min_samples: 100,
    max_drawdown_pct: null,
    limit_drawdown_pct: 10,
    edge_ok: false,
    stage: "PAPER",
    last_activity_at: new Date(NOW - HOUR).toISOString(),
    ...over,
  };
}

function hb(over: Partial<Heartbeat> = {}): Heartbeat {
  return { status: "ok", at: null, age_min: 5, health: "ok", detail: null, error: null, ...over };
}

describe("predVerdict", () => {
  const base = { n: 37, skill: 0, skill_ci_low: null, skill_ci_high: null, shrinkage_w: 0 };

  it("cold start reports progress toward the sample floor", () => {
    const v = predVerdict({ ...base, n: 4, status: "cold_start" }, 100);
    assert.equal(v.text, "Collecting — 4/100 settled, too early to judge");
    assert.equal(v.tone, "muted");
  });

  it("no forecasts yet still reads as collecting", () => {
    assert.equal(predVerdict(null, 100).text, "Collecting — 0/100 settled, too early to judge");
  });

  it("negative skill says how much worse and that orders are paused", () => {
    const v = predVerdict({ ...base, skill: -0.031, status: "blocked_negative_skill" }, 100);
    assert.equal(v.text, "No edge — AI is 3.1% worse than the market. New orders paused.");
    assert.equal(v.tone, "bad");
  });

  it("uncertain skill names the interval problem", () => {
    const v = predVerdict({ ...base, skill: 0.012, status: "blocked_uncertain" }, 100);
    assert.equal(
      v.text,
      "Not proven — AI is 1.2% better, but the 95% range still includes zero. New orders paused.",
    );
    assert.equal(v.tone, "warn");
  });

  it("calibrated skill shows the interval and trading weight", () => {
    const v = predVerdict(
      { n: 140, skill: 0.024, skill_ci_low: 0.006, skill_ci_high: 0.041, shrinkage_w: 0.4, status: "calibrated" },
      100,
    );
    assert.equal(v.text, "Edge — AI is 2.4% better (95% range 0.6% to 4.1%). Trading at 40% weight.");
    assert.equal(v.tone, "ok");
  });
});

describe("strategyStage", () => {
  it("live", () => {
    assert.equal(strategyStage(promo({ stage: "LIVE", mode: "live" }), NOW).stage, "Live");
  });

  it("ready waits for the CLI switch", () => {
    const s = strategyStage(promo({ stage: "READY", samples: 120, edge_ok: true }), NOW);
    assert.equal(s.stage, "Edge, waiting");
    assert.equal(s.reason, "Gate passed; switch to live by CLI");
  });

  it("idle when nothing happened in 7 days", () => {
    const stale = new Date(NOW - 8 * 24 * HOUR).toISOString();
    assert.equal(strategyStage(promo({ last_activity_at: stale }), NOW).stage, "Idle");
    assert.equal(strategyStage(promo({ last_activity_at: null }), NOW).stage, "Idle");
  });

  it("no edge once the sample floor is met without edge", () => {
    const s = strategyStage(promo({ samples: 100 }), NOW);
    assert.equal(s.stage, "No edge");
    assert.equal(s.reason, "100/100 samples, no edge after costs");
  });

  it("no edge when drawdown breaks the limit", () => {
    const s = strategyStage(promo({ samples: 100, edge_ok: true, max_drawdown_pct: 14 }), NOW);
    assert.equal(s.stage, "No edge");
    assert.equal(s.reason, "100/100 samples, drawdown 14.0% over 10% limit");
  });

  it("collecting below the sample floor", () => {
    const s = strategyStage(promo(), NOW);
    assert.equal(s.stage, "Collecting");
    assert.equal(s.reason, "37/100 samples");
  });

  it("marks halted strategies", () => {
    assert.equal(strategyStage(promo({ halted: true }), NOW).reason, "37/100 samples · halted");
  });
});

describe("systemVerdict", () => {
  it("all ok", () => {
    const v = systemVerdict({ scan: hb(), exec: hb(), settle: hb(), chain: hb() });
    assert.equal(v.text, "All jobs on schedule");
    assert.equal(v.short, "all jobs ok");
  });

  it("names the worst late job", () => {
    const v = systemVerdict({
      scan: hb(),
      exec: hb(),
      settle: hb({ health: "warn", age_min: 26 * 60 }),
      chain: hb(),
    });
    assert.equal(v.text, "settle has not run for 26h");
    assert.equal(v.short, "settle late 26h");
    assert.equal(v.tone, "warn");
  });

  it("a failure outranks a late job and carries the error's first line", () => {
    const v = systemVerdict({
      scan: hb({ health: "bad", status: "error", age_min: 12, error: "timeout\nstack" }),
      exec: hb(),
      settle: hb({ health: "warn", age_min: 3000 }),
      chain: hb(),
    });
    assert.equal(v.text, "scan failed 12m ago: timeout");
    assert.equal(v.tone, "bad");
  });

  it("never-run jobs", () => {
    const v = systemVerdict({
      scan: hb(),
      exec: hb(),
      settle: hb(),
      chain: hb({ health: "off", age_min: null, status: null }),
    });
    assert.equal(v.text, "chain has never run");
  });
});

describe("sourceLabel", () => {
  it("names the pricing source from the prompt version", () => {
    assert.equal(sourceLabel("v0.1.0"), "LLM, sees price");
    assert.equal(sourceLabel("v0.1.0-blind", true), "LLM blind");
    assert.equal(sourceLabel("qv1"), "Volatility model");
    assert.equal(sourceLabel(null, true), "—");
  });
});

describe("skillStatusLabel", () => {
  it("maps gate status to a short label, small samples first", () => {
    assert.equal(skillStatusLabel("blocked_negative_skill", 4).text, "Too few");
    assert.equal(skillStatusLabel("blocked_negative_skill", 14).text, "No edge");
    assert.equal(skillStatusLabel("blocked_uncertain", 14).text, "Not proven");
    assert.equal(skillStatusLabel("calibrated", 40).text, "Edge");
  });
});

describe("orderReason", () => {
  it("probability orders show AI vs market", () => {
    assert.equal(
      orderReason({ side: "buy", signal_json: { p: 0.62, m: 0.48 } }),
      "AI 0.62 vs market 0.48 · edge +0.14",
    );
  });

  it("trend orders fall back to the side", () => {
    assert.equal(orderReason({ side: "buy", signal_json: { bar_count: 50 } }), "Trend signal: go long");
    assert.equal(orderReason({ side: "sell" }), "Trend signal: exit to cash");
  });

  it("paper epoch resets are not labeled as trend signals", () => {
    assert.equal(
      orderReason({ side: "sell", data_flag: "legacy_reset", signal_json: { paper_reset: true } }),
      "Paper epoch reset",
    );
    assert.equal(orderReason({ side: "sell", signal_json: { paper_reset: true } }), "Paper epoch reset");
  });

  it("PRED orders without a stored forecast never read as trend signals", () => {
    assert.equal(
      orderReason({ side: "buy", strategy: "pred_edge_paper", lane: "PRED" }),
      "No forecast stored with this order",
    );
  });
});

describe("moneyVerdict", () => {
  it("formats equity, today and positions", () => {
    const v = moneyVerdict({ equity_usd: 125.4, today_pnl_usd: 1.2 }, 2);
    assert.equal(v.text, "$125.40 equity · +$1.20 today · 2 open positions");
    assert.equal(v.tone, "ok");
  });

  it("negative day and a single position", () => {
    const v = moneyVerdict({ equity_usd: 99, today_pnl_usd: -0.5 }, 1);
    assert.equal(v.text, "$99.00 equity · -$0.50 today · 1 open position");
    assert.equal(v.tone, "bad");
  });
});
