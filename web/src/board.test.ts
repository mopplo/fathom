import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  backtestEdgeOk,
  buildDeskAlerts,
  buildEvidence,
  collapseRecentOrders,
  divergenceSkill,
  evidenceRows,
  reliabilityBuckets,
  skillSeries,
  computePredCalibration,
  groupCalibrationByVersion,
  buildTrendStatus,
  enrichOpenPositions,
  openPositionCount,
  laneForVenue,
  lastActivityByStrategy,
  liveEdge,
  parseClobTokenIds,
  summarizeChainSignals,
  summarizeStrategyEquity,
} from "./board.ts";

describe("board helpers", () => {
  it("parses clobTokenIds from raw market json", () => {
    assert.deepEqual(parseClobTokenIds({ clobTokenIds: '["yes","no"]' }), ["yes", "no"]);
    assert.deepEqual(parseClobTokenIds({ clobTokenIds: ["a", "b"] }), ["a", "b"]);
    assert.deepEqual(parseClobTokenIds({}), []);
  });

  it("maps venues to lanes", () => {
    assert.equal(laneForVenue("polymarket"), "PRED");
    assert.equal(laneForVenue("cex"), "CRYPTO");
    assert.equal(laneForVenue("other"), "CHAIN");
  });

  it("tracks the newest activity per strategy, using forecasts for forecast-only ones", () => {
    const out = lastActivityByStrategy(
      [
        { strategy: "cex_ma_paper", created_at: "2026-12-20T00:00:00Z" },
        { strategy: "cex_ma_paper", created_at: "2026-12-22T00:00:00Z" },
        { strategy: "pred_edge_paper", created_at: "2026-12-21T00:00:00Z" },
        { strategy: "", created_at: "2026-12-23T00:00:00Z" },
      ],
      "2026-12-23T06:00:00Z",
    );
    assert.equal(out.get("cex_ma_paper"), "2026-12-22T00:00:00Z");
    assert.equal(out.get("pred_edge_paper"), "2026-12-21T00:00:00Z");
    assert.equal(out.get("polymarket_prob"), "2026-12-23T06:00:00Z");
    assert.equal(out.get("crypto_tsmom_daily"), undefined);
    assert.equal(lastActivityByStrategy([], null).size, 0);
  });

  it("keeps only settled yes/no rows from the requested arm, oldest first", () => {
    const fc = (p: number, m: number, v = "v1", model = "a") => ({ p, m, prompt_version: v, model });
    const rows = evidenceRows(
      [
        { market_id: "b", outcome: "no", brier_ai: 0.04, brier_market: 0.09, created_at: "2026-12-10T00:00:00Z", forecasts: fc(0.2, 0.3) },
        { market_id: "a", outcome: "yes", brier_ai: 0.16, brier_market: 0.25, created_at: "2026-12-01T00:00:00Z", forecasts: [fc(0.6, 0.5)] },
        { market_id: "c", outcome: "unknown", brier_ai: 0.1, brier_market: 0.1, created_at: "2026-12-02T00:00:00Z", forecasts: fc(0.5, 0.5) },
        { market_id: "d", outcome: "yes", brier_ai: 0.1, brier_market: 0.1, created_at: "2026-12-03T00:00:00Z", forecasts: fc(0.5, 0.5, "v2") },
      ],
      { prompt_version: "v1", model: "a" },
    );
    assert.deepEqual(
      rows.map((r) => [r.market_id, r.yes, r.p]),
      [
        ["a", true, 0.6],
        ["b", false, 0.2],
      ],
    );
    assert.deepEqual(evidenceRows([], null), []);
  });

  it("buckets probabilities into ten reliability bins", () => {
    const b = reliabilityBuckets([0.05, 0.08, 0.55, 1.0], [false, true, true, true]);
    assert.equal(b.length, 10);
    assert.equal(b[0].n, 2);
    assert.ok(Math.abs((b[0].mean_p ?? 0) - 0.065) < 1e-9);
    assert.equal(b[0].hit_rate, 0.5);
    assert.equal(b[5].n, 1);
    assert.equal(b[9].n, 1);
    assert.equal(b[3].n, 0);
    assert.equal(b[3].hit_rate, null);
  });

  it("accumulates skill by settlement week", () => {
    const row = (created_at: string, ai: number, mkt: number) => ({
      market_id: created_at, p: 0.5, m: 0.5, yes: true, brier_ai: ai, brier_market: mkt, created_at,
    });
    const series = skillSeries(
      [
        row("2026-12-01T00:00:00Z", 0.1, 0.2),
        row("2026-12-02T00:00:00Z", 0.1, 0.2),
        row("2026-12-09T00:00:00Z", 0.3, 0.2),
      ],
      50,
    );
    assert.equal(series.length, 2);
    assert.equal(series[0].week, "2026-11-30");
    assert.equal(series[0].n, 2);
    assert.ok(Math.abs(series[0].skill - 0.5) < 1e-9);
    assert.equal(series[1].week, "2026-12-07");
    assert.equal(series[1].n, 3);
    assert.ok(Math.abs(series[1].skill - (1 - 0.5 / 0.6)) < 1e-9);
  });

  it("scores only forecasts that diverged from the market", () => {
    const row = (p: number, m: number, ai: number, mkt: number) => ({
      market_id: `${p}`, p, m, yes: true, brier_ai: ai, brier_market: mkt, created_at: "2026-12-01T00:00:00Z",
    });
    const d = divergenceSkill([row(0.7, 0.5, 0.09, 0.25), row(0.52, 0.5, 0.5, 0.1), row(0.4, 0.5, 0.36, 0.25)]);
    assert.equal(d.n, 2);
    assert.ok(Math.abs((d.brier_ai ?? 0) - 0.225) < 1e-9);
    assert.ok(Math.abs((d.skill ?? 0) - (1 - 0.45 / 0.5)) < 1e-9);
    assert.equal(divergenceSkill([]).n, 0);
    assert.equal(buildEvidence([]).n, 0);
  });

  it("computes live edge", () => {
    assert.ok(Math.abs((liveEdge(0.6, 0.4) ?? 0) - 0.2) < 1e-9);
    assert.equal(liveEdge(null, 0.4), null);
  });

  it("summarizes true equity from snapshots and falls back to bankroll + realized", () => {
    const out = summarizeStrategyEquity({
      dayIso: "2026-12-23T00:00:00.000Z",
      controls: [
        {
          strategy: "cex_ma_paper",
          lane: "CRYPTO",
          mode: "paper",
          halted: false,
          halt_reason: "",
          bankroll_usd: 100,
          daily_loss_limit_usd: 5,
        },
        {
          strategy: "pred_edge_paper",
          lane: "PRED",
          mode: "paper",
          halted: false,
          halt_reason: "",
          bankroll_usd: 500,
          daily_loss_limit_usd: 25,
        },
      ],
      snapshots: [
        {
          strategy: "cex_ma_paper",
          mode: "paper",
          ts: "2026-12-23T01:00:00.000Z",
          cash: 50,
          mtm_value: 50,
          realized: 0,
          unrealized: 0,
        },
        {
          strategy: "cex_ma_paper",
          mode: "paper",
          ts: "2026-12-23T02:00:00.000Z",
          cash: 50,
          mtm_value: 52.5,
          realized: 0,
          unrealized: 2.5,
        },
      ],
      positions: [
        {
          strategy: "pred_edge_paper",
          mode: "paper",
          qty: 0,
          avg_price: 0.34,
          realized_pnl_usd: 22.8,
        },
      ],
    });

    assert.equal(out.summaryByStrategy.cex_ma_paper.equity_usd, 102.5);
    assert.equal(out.summaryByStrategy.cex_ma_paper.today_pnl_usd, 2.5);
    assert.equal(out.equityByStrategy.cex_ma_paper.length, 2);
    assert.equal(out.equityByStrategy.cex_ma_paper[1].equity, 102.5);

    // Fallback when no snapshots exist yet: bankroll + realized, NOT negative cashflow
    assert.equal(out.summaryByStrategy.pred_edge_paper.equity_usd, 522.8);
    assert.equal(out.summaryByStrategy.pred_edge_paper.realized_usd, 22.8);
    assert.equal(out.todayPnlByStrategy.pred_edge_paper, 0);
  });

  it("computes PRED calibration skill and gates negative skill to weight 0", () => {
    const rows = Array.from({ length: 100 }, (_, i) => ({
      brier_ai: 0.226,
      brier_market: 0.193,
      category: i < 20 ? "crypto" : "politics",
    }));
    const cal = computePredCalibration(rows);
    assert.equal(cal.n, 100);
    assert.equal(cal.status, "blocked_negative_skill");
    assert.equal(cal.shrinkage_w, 0);
    assert.ok((cal.skill ?? 0) < 0);
    assert.equal(cal.by_category.crypto.shrinkage_w, 0);

    const good = computePredCalibration(
      Array.from({ length: 120 }, () => ({ brier_ai: 0.16, brier_market: 0.2, category: "macro", outcome: "yes", forecasts: { p: 0.8, m: 0.5, spread: 0.02 } })),
    );
    assert.equal(good.status, "calibrated");
    assert.ok(Math.abs(good.shrinkage_w - 0.8) < 1e-6);
  });

  it("blocks a positive but statistically indistinguishable skill and reports the interval", () => {
    const market = Array.from({ length: 100 }, (_, i) => 0.15 + (i % 10) * 0.01);
    // AI is better on average by a hair, but pair by pair it is noise.
    const ai = market.map((m, i) => m + (i % 2 ? 0.12 : -0.12) * ((i % 7) / 7) - 0.004);
    const rows = market.map((m, i) => ({ brier_ai: ai[i], brier_market: m }));
    const cal = computePredCalibration(rows);
    assert.ok((cal.skill ?? 0) > 0);
    assert.ok(cal.skill_ci_low != null && cal.skill_ci_low <= 0);
    assert.equal(cal.status, "blocked_uncertain");
    assert.equal(cal.shrinkage_w, 0);

    const clear = computePredCalibration(
      Array.from({ length: 30 }, () => ({ brier_ai: 0.16, brier_market: 0.2 })),
    );
    assert.ok(Math.abs((clear.skill_ci_low ?? 0) - 0.2) < 1e-9);
  });

  it("groups outcomes by prompt version and model so arms never mix", () => {
    const mk = (n: number, ai: number, version: string, model: string, at: string) =>
      Array.from({ length: n }, () => ({
        brier_ai: ai,
        brier_market: 0.2,
        created_at: at,
        outcome: "yes",
        forecasts: { prompt_version: version, model, p: 0.8, m: 0.5, spread: 0.02 },
      }));
    const groups = groupCalibrationByVersion([
      ...mk(100, 0.25, "v0.1.0", "kimi-k3", "2026-12-20T00:00:00Z"),
      ...mk(30, 0.3, "v0.1.0-blind", "kimi-k3", "2026-12-21T00:00:00Z"),
      ...mk(100, 0.1, "qv1", "quant_lognormal", "2026-12-22T00:00:00Z"),
      { brier_ai: 0.1, brier_market: 0.2, forecasts: null },
      { brier_ai: 0.1, brier_market: 0.2, forecasts: [{ prompt_version: "v0.1.0", model: "kimi-k3" }] },
    ]);
    const byKey = Object.fromEntries(groups.map((g) => [`${g.prompt_version}|${g.model}`, g]));
    assert.equal(byKey["v0.1.0|kimi-k3"].bucket.n, 101);
    assert.equal(byKey["v0.1.0-blind|kimi-k3"].bucket.n, 30);
    assert.equal(byKey["qv1|quant_lognormal"].bucket.status, "calibrated");
    assert.equal(byKey["v0.1.0|kimi-k3"].bucket.status, "blocked_negative_skill");
    assert.equal(groups.length, 4);
    assert.equal(groups.find((g) => g.prompt_version === "unknown")?.bucket.n, 1);
  });

  it("collapses consecutive duplicate rejected orders and resolves market question", () => {
    const marketQuestions = new Map([["0xabc123456789", "Will BTC hit $150k in 2026?"]]);
    const raw = [
      ...Array.from({ length: 8 }, (_, idx) => ({
        id: 100 - idx,
        strategy: "cex_ma_paper",
        lane: "CRYPTO",
        symbol_or_market: "BTCUSDT",
        side: "buy",
        status: "rejected",
        reject_reason: "halted:daily_loss_limit",
        requested_size_usd: 15,
        created_at: `2026-12-22T10:0${idx}:00Z`,
      })),
      {
        id: 50,
        strategy: "pred_edge_paper",
        lane: "PRED",
        symbol_or_market: "0xabc123456789",
        side: "yes",
        status: "filled",
        reject_reason: "",
        requested_size_usd: 12,
        created_at: "2026-12-22T09:00:00Z",
      },
    ];
    const collapsed = collapseRecentOrders(raw, marketQuestions);
    assert.equal(collapsed.length, 2);
    assert.equal(collapsed[0].repeat_count, 8);
    assert.equal(collapsed[0].title, "BTCUSDT");
    assert.equal(collapsed[1].repeat_count, 1);
    assert.equal(collapsed[1].title, "Will BTC hit $150k in 2026?");
  });

  it("enriches open positions with question, NO-side mark price, and unrealized PnL", () => {
    const questions = new Map([["0xdef999", "Will Fed cut rates in Jan?"]]);
    const predYesPrices = new Map([["0xdef999", 0.3]]);
    const cryptoMarks = new Map([["ETHUSDT", 3500]]);
    const out = enrichOpenPositions({
      positions: [
        {
          strategy: "pred_edge_paper",
          lane: "PRED",
          mode: "paper",
          symbol_or_market: "0xdef999",
          side: "no",
          qty: 20,
          avg_price: 0.6,
          opened_at: "2026-12-23T00:00:00Z",
        },
        {
          strategy: "cex_ma_paper",
          lane: "CRYPTO",
          mode: "paper",
          symbol_or_market: "ETHUSDT",
          side: "long",
          qty: 0.02,
          avg_price: 3400,
          opened_at: "2026-12-22T00:00:00Z",
        },
      ],
      marketQuestions: questions,
      predYesPrices,
      cryptoMarks,
      nowMs: Date.parse("2026-12-23T12:00:00Z"),
    });
    assert.equal(out.length, 2);
    // NO side mark = 1 - 0.30 = 0.70; unrealized = (0.70 - 0.60) * 20 = +2.0
    assert.equal(out[0].title, "Will Fed cut rates in Jan?");
    assert.ok(Math.abs(out[0].mark_price - 0.7) < 1e-9);
    assert.ok(Math.abs(out[0].unrealized_usd - 2.0) < 1e-9);
    assert.equal(out[0].age_hours, 12);
    assert.ok(Math.abs(out[1].unrealized_usd - 2.0) < 1e-9);
  });

  it("marks unsellable crypto leftovers as dust and leaves them out of the open count", () => {
    const out = enrichOpenPositions({
      positions: [
        {
          strategy: "crypto_tsmom_daily",
          lane: "CRYPTO",
          mode: "paper",
          symbol_or_market: "ETHUSDT",
          side: "long",
          qty: 0.00007085782678804,
          avg_price: 3500,
        },
        {
          strategy: "crypto_tsmom_daily",
          lane: "CRYPTO",
          mode: "paper",
          symbol_or_market: "BTCUSDT",
          side: "long",
          qty: 0.002,
          avg_price: 100000,
        },
      ],
      marketQuestions: new Map(),
      predYesPrices: new Map(),
      cryptoMarks: new Map([
        ["ETHUSDT", 3500],
        ["BTCUSDT", 100000],
      ]),
    });
    assert.equal(out[0].dust, true);
    assert.equal(out[1].dust, false);
    assert.equal(openPositionCount(out), 1);
  });

  it("builds epoch equity, drawdown, BTC hold and the reason a trend run did not trade", () => {
    const status = buildTrendStatus({
      epochStartedAt: "2026-12-30T00:01:00.000Z",
      nowMs: Date.parse("2026-12-30T12:00:00.000Z"),
      bankroll: 200,
      equity: 196,
      todayPnl: -4,
      dailyLossLimit: 20,
      haltDrawdown: 0.2,
      snapshots: [
        { ts: "2026-12-29T00:00:00.000Z", cash: 200, mtm_value: 0 },
        { ts: "2026-12-30T00:01:00.000Z", cash: 200, mtm_value: 0 },
        { ts: "2026-12-30T06:00:00.000Z", cash: 100, mtm_value: 110 },
        { ts: "2026-12-30T12:00:00.000Z", cash: 196, mtm_value: 0 },
      ],
      btcCloses: [
        { t: "2026-12-30T00:01:00.000Z", close: 100 },
        { t: "2026-12-30T06:00:00.000Z", close: 110 },
        { t: "2026-12-30T12:00:00.000Z", close: 105 },
      ],
      dailyRun: {
        status: "ok",
        finished_at: "2026-12-30T00:02:00.000Z",
        detail: { signals: 0, fills: 0 },
      },
    });
    assert.equal(status.equity.length, 3);
    assert.equal(status.equity[0].equity, 200);
    assert.ok(Math.abs(status.drawdown[2].equity - -0.066666) < 1e-4);
    assert.equal(status.btc_hold[0].equity, 200);
    assert.ok(Math.abs(status.btc_hold[1].equity - 220) < 1e-9);
    assert.equal(status.last_result, "ok");
    assert.equal(status.no_trade_reason, "No direction change");
    assert.equal(status.next_run_at, "2026-12-31T00:01:00.000Z");
    assert.ok(Math.abs(status.halt_room - (0.2 - 0.066666)) < 1e-3);
    assert.equal(status.daily_loss_room, 16);
  });

  it("explains an epoch wait before the first paper run", () => {
    const status = buildTrendStatus({
      epochStartedAt: "2026-12-30T00:01:00.000Z",
      nowMs: Date.parse("2026-12-29T12:00:00.000Z"),
      bankroll: 200,
      equity: 200,
      todayPnl: 0,
      dailyLossLimit: 20,
      haltDrawdown: 0.2,
      snapshots: [],
      btcCloses: [],
      dailyRun: null,
    });
    assert.equal(status.equity.length, 0);
    assert.equal(status.no_trade_reason, "Waiting for the paper epoch to start");
    assert.equal(status.next_run_at, "2026-12-30T00:01:00.000Z");
  });

  it("summarizes chain signal forward returns and builds actionable alerts", () => {
    const chain = summarizeChainSignals([
      { kind: "buy_pressure", ret_1h: 0.05, ret_4h: 0.12, ret_24h: null },
      { kind: "buy_pressure", ret_1h: -0.02, ret_4h: -0.04, ret_24h: -0.1 },
    ]);
    assert.equal(chain[0].kind, "buy_pressure");
    assert.equal(chain[0].total, 2);
    assert.equal(chain[0].n_4h, 2);
    assert.ok(Math.abs((chain[0].mean_ret_4h ?? 0) - 0.04) < 1e-9);
    assert.equal(chain[0].win_rate_4h, 0.5);
    assert.ok(Math.abs((chain[0].median_ret_4h ?? 0) - 0.04) < 1e-9);
    assert.equal(chain[0].median_ret_24h, -0.1);

    const skewed = summarizeChainSignals([
      { kind: "new_pool", ret_24h: -0.2 },
      { kind: "new_pool", ret_24h: -0.1 },
      { kind: "new_pool", ret_24h: 3.0 },
    ]);
    assert.equal(skewed[0].median_ret_24h, -0.1);
    assert.ok((skewed[0].mean_ret_24h ?? 0) > 0.8);

    const net = summarizeChainSignals(
      [
        { kind: "a", created_at: "2026-12-20T00:00:00Z", ret_24h: 0.05 },
        { kind: "a", created_at: "2026-12-20T00:00:00Z", ret_24h: 0.03 },
        { kind: "a", created_at: "2026-12-20T00:00:00Z", ret_24h: 0.01 },
        // matured long ago and never evaluated: the pair vanished
        { kind: "a", created_at: "2026-12-20T00:00:00Z", ret_24h: null },
        // too young to evaluate yet: must not count as missing
        { kind: "a", created_at: "2026-12-23T23:00:00Z", ret_24h: null },
      ],
      { now: Date.parse("2026-12-24T00:00:00Z"), roundTripCost: 0.02 },
    );
    const cell = net[0].cells["24h"];
    assert.equal(cell.n, 3);
    assert.equal(cell.missing, 1);
    assert.ok(Math.abs(cell.missing_rate - 0.25) < 1e-9);
    assert.ok(Math.abs((cell.net_median ?? 0) - 0.01) < 1e-9);
    assert.ok(Math.abs((cell.net_win_rate ?? 0) - 2 / 3) < 1e-9);
    // 3 observed (net +0.03, +0.01, -0.01) plus one vanished pair counted as -100%
    assert.ok(Math.abs(cell.conservative_net_median ?? 1) < 1e-9);
    assert.equal(cell.significant, false);

    const strong = summarizeChainSignals(
      [
        ...Array.from({ length: 40 }, () => ({ kind: "up", ret_1h: 0.08 })),
        ...Array.from({ length: 40 }, () => ({ kind: "flat", ret_1h: 0.001 })),
        ...Array.from({ length: 40 }, (_, i) => ({ kind: "noise", ret_1h: i % 2 ? 0.05 : -0.05 })),
      ],
      { now: Date.parse("2026-12-24T00:00:00Z"), roundTripCost: 0.02 },
    );
    const byKind = Object.fromEntries(strong.map((s) => [s.kind, s.cells["1h"]]));
    assert.equal(byKind.up.significant, true);
    assert.equal(byKind.flat.significant, false);
    assert.equal(byKind.noise.significant, false);
    assert.ok(byKind.up.net_median_ci && byKind.up.net_median_ci[0] > 0);

    const alerts = buildDeskAlerts({
      controls: [
        {
          strategy: "cex_ma_paper",
          lane: "CRYPTO",
          halted: true,
          halt_reason: "daily_loss_limit",
          max_open_positions: 5,
        },
        {
          strategy: "pred_edge_paper",
          lane: "PRED",
          halted: false,
          halt_reason: "",
          max_open_positions: 2,
        },
      ],
      openPositions: [
        { strategy: "pred_edge_paper" },
        { strategy: "pred_edge_paper" },
      ],
      predCalibration: {
        n: 66,
        brier_ai: 0.226,
        brier_market: 0.193,
        skill: -0.171,
        shrinkage_w: 0,
        status: "blocked_negative_skill",
        by_category: {},
      },
      heartbeats: {
        scan: { health: "warn", age_min: 240, error: null },
        exec: { health: "ok", age_min: 1, error: null },
      },
    });
    assert.ok(alerts.some((a) => a.id.includes("halt:cex_ma_paper")));
    assert.ok(alerts.some((a) => a.id === "pred:calibration_gate"));
    assert.ok(alerts.some((a) => a.id === "cap:pred_edge_paper"));
    assert.ok(alerts.some((a) => a.id === "job:scan"));
  });
});

describe("backtestEdgeOk", () => {
  it("requires positive pnl and positive excess over buy-and-hold", () => {
    assert.equal(backtestEdgeOk({ pnl: -0.77, excess_pnl: 53 }), false);
    assert.equal(backtestEdgeOk({ pnl: 5, excess_pnl: -1 }), false);
    assert.equal(backtestEdgeOk({ pnl: 5, excess_pnl: 1 }), true);
    assert.equal(backtestEdgeOk({ pnl: 5 }), true);
    assert.equal(backtestEdgeOk({}), false);
    assert.equal(backtestEdgeOk(null), false);
  });
});
