import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { parseBinanceTrade, parsePolymarketFrame } from "./parse.ts";

describe("ws parsers", () => {
  it("parses polymarket best_bid_ask", () => {
    const ticks = parsePolymarketFrame({
      event_type: "best_bid_ask",
      asset_id: "tok1",
      best_bid: "0.40",
      best_ask: "0.42",
    });
    assert.equal(ticks.length, 1);
    assert.equal(ticks[0].assetId, "tok1");
    assert.ok(Math.abs((ticks[0].mid ?? 0) - 0.41) < 1e-9);
  });

  it("parses book top of book", () => {
    const ticks = parsePolymarketFrame({
      event_type: "book",
      asset_id: "tok2",
      bids: [{ price: "0.30", size: "10" }],
      asks: [{ price: "0.34", size: "8" }],
    });
    assert.equal(ticks[0].mid, 0.32);
  });

  it("parses binance trade stream", () => {
    const trade = parseBinanceTrade({
      stream: "btcusdt@trade",
      data: { s: "BTCUSDT", p: "95000.5" },
    });
    assert.deepEqual(trade, { symbol: "BTCUSDT", price: 95000.5 });
  });
});
