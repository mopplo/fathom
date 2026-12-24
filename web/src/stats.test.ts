import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  benjaminiHochberg,
  median,
  medianCi,
  seededRandom,
  signTestPValue,
  signTestPValueGreater,
  skillCi,
  wilsonCi,
} from "./stats.ts";

function lcg(seed: number) {
  return seededRandom(seed);
}

describe("stats", () => {
  it("seededRandom is deterministic and in range", () => {
    const a = lcg(1);
    const b = lcg(1);
    for (let i = 0; i < 20; i++) {
      const x = a();
      assert.equal(x, b());
      assert.ok(x >= 0 && x < 1);
    }
  });

  it("median handles odd and even", () => {
    assert.equal(median([3, 1, 2]), 2);
    assert.equal(median([4, 1, 3, 2]), 2.5);
  });

  it("skillCi is reproducible and collapses for constant samples", () => {
    const ai = Array.from({ length: 40 }, () => 0.175);
    const mkt = Array.from({ length: 40 }, () => 0.2);
    const ci = skillCi(ai, mkt);
    assert.ok(ci);
    assert.ok(Math.abs(ci[0] - 0.125) < 1e-9 && Math.abs(ci[1] - 0.125) < 1e-9);
    const r = lcg(5);
    const noisyAi = Array.from({ length: 50 }, () => r() * 0.4);
    const noisyMkt = Array.from({ length: 50 }, () => r() * 0.4);
    assert.deepEqual(skillCi(noisyAi, noisyMkt), skillCi(noisyAi, noisyMkt));
    assert.equal(skillCi([], []), null);
  });

  it("skillCi straddles zero for unpaired noise and clears it for a real edge", () => {
    const r = lcg(9);
    const market = Array.from({ length: 80 }, () => 0.15 + r() * 0.1);
    const shuffled = [...market].sort(() => r() - 0.5);
    const noise = skillCi(shuffled, market);
    assert.ok(noise && noise[0] < 0 && noise[1] > 0);
    const better = market.map((m) => m * 0.7 + (r() - 0.5) * 0.02);
    const edge = skillCi(better, market);
    assert.ok(edge && edge[0] > 0);
  });

  it("medianCi brackets the median", () => {
    const values = [-0.2, -0.1, -0.1, 0, 0.05, 0.1, 0.3, 3.0, -0.05, 0.02];
    const ci = medianCi(values);
    assert.ok(ci);
    assert.ok(ci[0] <= median(values) && median(values) <= ci[1]);
    assert.equal(medianCi([]), null);
  });

  it("wilsonCi matches the closed form", () => {
    const ci = wilsonCi(5, 10);
    assert.ok(ci);
    assert.ok(Math.abs(ci[0] - 0.2366) < 1e-3 && Math.abs(ci[1] - 0.7634) < 1e-3);
    assert.equal(wilsonCi(0, 0), null);
  });

  it("signTestPValue is the exact two-sided binomial tail", () => {
    assert.equal(signTestPValue(0, 0), 1);
    assert.ok(Math.abs(signTestPValue(5, 5) - 1) < 1e-12);
    assert.ok(Math.abs(signTestPValue(9, 1) - 0.021484375) < 1e-9);
    assert.ok(Math.abs(signTestPValue(0, 10) - 2 / 1024) < 1e-12);
  });

  it("signTestPValueGreater only rewards a positive majority", () => {
    assert.ok(Math.abs(signTestPValueGreater(10, 0) - 1 / 1024) < 1e-12);
    assert.ok(signTestPValueGreater(0, 10) > 0.99);
    assert.equal(signTestPValueGreater(0, 0), 1);
  });

  it("benjaminiHochberg keeps only the strongest discoveries", () => {
    assert.deepEqual(benjaminiHochberg([0.001, 0.008, 0.039, 0.041, 0.2, 0.9]), [
      true,
      true,
      false,
      false,
      false,
      false,
    ]);
    assert.deepEqual(benjaminiHochberg([]), []);
  });
});
