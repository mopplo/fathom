import assert from "node:assert/strict";
import test from "node:test";
import { sma, sparkPoints } from "./sparkline.ts";

test("sparkPoints maps endpoints", () => {
  const pts = sparkPoints([0, 10], 100, 20, 0);
  assert.equal(pts.startsWith("0.0,"), true);
  assert.ok(pts.includes("100.0,"));
});

test("sma window", () => {
  const out = sma([1, 2, 3, 4], 2);
  assert.equal(out[0], null);
  assert.equal(out[1], 1.5);
  assert.equal(out[3], 3.5);
});
