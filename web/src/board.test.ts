import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { laneForVenue, liveEdge, parseClobTokenIds } from "./board.ts";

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

  it("computes live edge", () => {
    assert.ok(Math.abs((liveEdge(0.6, 0.4) ?? 0) - 0.2) < 1e-9);
    assert.equal(liveEdge(null, 0.4), null);
  });
});
