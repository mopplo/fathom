import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  buildDeskAlerts,
  computePredCalibration,
  evidenceRows,
  groupCalibrationByVersion,
  shadowReturns,
} from "./board.ts";
import { cryptoPaperStats, cumulativeInvested, evaluateCryptoPaper } from "./returns.ts";

function outcome(
  id: number,
  market: string,
  p: number,
  m: number,
  yes: boolean,
  spread: number | null = 0.02,
  version = "v0.2.0",
  model = "model-a",
) {
  const y = yes ? 1 : 0;
  const at = new Date(Date.UTC(2026, 11, 1, 0, id)).toISOString();
  return {
    forecast_id: id,
    market_id: market,
    outcome: yes ? "yes" : "no",
    brier_ai: (p - y) ** 2,
    brier_market: (m - y) ** 2,
    created_at: at,
    forecasts: {
      id,
      p,
      m,
      prompt_version: version,
      model,
      created_at: at,
      market_snapshots: { spread },
    },
  };
}

describe("returns and deduplication", () => {
  const rows = [
    outcome(2, "a", 0.9, 0.5, true),
    outcome(1, "a", 0.7, 0.5, true),
    outcome(3, "b", 0.7, 0.5, false, null, "v0.2.0", "model-b"),
    outcome(4, "c", 0.55, 0.5, true),
    outcome(5, "d", 0.2, 0.5, false),
    outcome(6, "a", 0.7, 0.5, true, 0.02, "v0.1.0"),
  ];

  it("keeps the earliest settled forecast per version and market", () => {
    const groups = groupCalibrationByVersion(rows);
    const current = groups.find((g) => g.prompt_version === "v0.2.0");
    assert.equal(current?.bucket.n, 4);
    assert.deepEqual(current?.models, ["model-a", "model-b"]);
    const ev = evidenceRows(rows, { prompt_version: "v0.2.0", model: "free-router" });
    assert.equal(ev.length, 4);
    assert.equal(ev.find((r) => r.market_id === "a")?.p, 0.7);
    assert.equal(computePredCalibration(rows.filter((r) => r.forecasts.prompt_version === "v0.2.0")).n, 4);
  });

  it("computes equal-stake YES returns after spread and fees", () => {
    const ev = evidenceRows(rows, { prompt_version: "v0.2.0", model: "free-router" });
    const s = shadowReturns(ev);
    assert.equal(s.n, 2);
    const a = 1 / (0.5 + 0.01 + 0.05 * 0.51 * 0.49) - 1;
    const free = shadowReturns(ev.map((r) => ({ ...r, fee_rate: 0 })));
    assert.ok(Math.abs((free.mean_return ?? 0) - ((1 / 0.51 - 1) - 1) / 2) < 1e-9);
    const b = -1;
    assert.ok(Math.abs((s.mean_return ?? 0) - (a + b) / 2) < 1e-9);
    assert.ok(Math.abs(s.pnl_usd - 10 * (a + b)) < 1e-9);
    assert.ok(s.ci_low != null && s.ci_high != null && s.ci_low <= s.ci_high);
  });

  it("sums cumulative buy costs for the matching strategy and mode", () => {
    const invested = cumulativeInvested(
      [
        { price: 0.5, qty: 10, fee_usd: 0.1, mode: "paper", exec_orders: { strategy: "x", side: "buy" } },
        { price: 0.8, qty: 10, fee_usd: 0.1, mode: "paper", exec_orders: { strategy: "x", side: "sell" } },
        { price: 2, qty: 3, fee_usd: 0, mode: "paper", strategy: "x", side: "buy" },
        { price: 100, qty: 1, fee_usd: 0, mode: "live", strategy: "x", side: "buy" },
      ],
      [{ strategy: "x", mode: "paper" }],
    );
    assert.ok(Math.abs(invested.x - 11.1) < 1e-9);
  });

  it("alerts on rejected exits and stale marks", () => {
    const alerts = buildDeskAlerts({
      controls: [],
      openPositions: [
        { strategy: "cex_ma_paper", symbol_or_market: "BTCUSDT", mode: "paper", lane: "CRYPTO", title: "BTC" },
        { strategy: "pred_edge_paper", symbol_or_market: "m1", mode: "paper", lane: "PRED", title: "M", mark_stale: true },
      ],
      predCalibration: computePredCalibration([]),
      heartbeats: {},
      orders: [
        {
          strategy: "cex_ma_paper",
          symbol_or_market: "BTCUSDT",
          mode: "paper",
          side: "sell",
          status: "rejected",
          reject_reason: "max_order_usd",
          created_at: "2026-12-01T00:00:00Z",
        },
      ],
    });
    assert.ok(alerts.some((a) => a.id === "exit:cex_ma_paper:BTCUSDT"));
    assert.ok(alerts.some((a) => a.id === "marks:stale"));
  });
});

import { summarizeChainSignals } from "./board.ts";

describe("chain deduplication", () => {
  it("keeps non-overlapping signals per pair, kind and horizon", () => {
    const base = Date.parse("2026-12-01T00:00:00Z");
    const sig = (id: number, hour: number, ret: number | null, pair = "p1") => ({
      id,
      kind: "buy_pressure",
      chain_id: "sol",
      pair_address: pair,
      created_at: new Date(base + hour * 3600_000).toISOString(),
      ret_1h: ret,
      ret_4h: ret,
      ret_24h: ret,
    });
    const out = summarizeChainSignals(
      [sig(3, 24, null), sig(1, 0, 0.12), sig(2, 2, 0.52), sig(4, 3, 0.22, "p2")],
      { now: base + 100 * 3600_000 },
    )[0];
    assert.equal(out.cells["1h"].n, 3);
    assert.equal(out.cells["1h"].missing, 1);
    const c = out.cells["24h"];
    assert.equal(c.n, 2);
    assert.equal(c.missing, 1);
    assert.ok(Math.abs((c.net_mean ?? 0) - 0.15) < 1e-9);
    assert.ok(Math.abs((c.conservative_net_mean ?? 0) - (0.1 + 0.2 - 1) / 3) < 1e-9);
    assert.ok(Math.abs((c.conservative_net_median ?? 0) - 0.1) < 1e-9);
  });
});

describe("crypto paper evaluation", () => {
  it("counts full closes and requires paper evidence before promotion", () => {
    const start = Date.parse("2026-12-01T00:00:00Z");
    const fills = ["buy", "sell", "buy", "buy", "sell"].map((side, i) => ({
      id: i + 1,
      mode: "paper",
      created_at: new Date(start + i * 1000).toISOString(),
      qty: i === 4 ? 1 : 1,
      exec_orders: { strategy: "crypto_tsmom_daily", side, symbol_or_market: "BTCUSDT" },
    }));
    const stats = cryptoPaperStats(fills, "crypto_tsmom_daily");
    assert.equal(stats.closed, 1);
    assert.equal(stats.first, start);

    const base = {
      strategy: "crypto_tsmom_daily",
      start,
      closed: 5,
      equity: 110,
      bankroll: 100,
      benchmark: 0.05,
      now: start + 30 * 86_400_000,
    };
    const gate = {
      ready: true,
      collecting: false,
      days: 30,
      closed: 5,
      median_deviation: 0.001,
      message: "All live checks passed",
      evaluated_at: new Date(base.now).toISOString(),
      checks: [],
    };
    assert.equal(evaluateCryptoPaper(base).ready, false);
    assert.equal(evaluateCryptoPaper({ ...base, gate }).ready, true);
    const blocked = evaluateCryptoPaper({
      ...base,
      gate: { ...gate, ready: false, collecting: true, message: "Paper 2/30 days" },
    });
    assert.equal(blocked.ready, false);
    assert.equal(blocked.reason, "Paper 2/30 days");
    assert.equal(
      evaluateCryptoPaper({ ...base, gate, now: base.now + 7 * 3600_000 }).ready,
      false,
    );
    assert.equal(evaluateCryptoPaper({ ...base, gate, strategy: "cex_ma_paper" }).ready, false);
  });
});
