import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { fmtSigned, liveEdge } from "./edge.ts";

describe("edge helpers", () => {
  it("liveEdge and fmtSigned", () => {
    assert.ok(Math.abs((liveEdge(0.55, 0.5) ?? 0) - 0.05) < 1e-9);
    assert.equal(fmtSigned(0.05), "+0.050");
    assert.equal(fmtSigned(-0.02), "-0.020");
    assert.equal(fmtSigned(null), "—");
  });
});
