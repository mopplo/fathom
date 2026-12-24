// Small statistics helpers shared by the dashboard. Resampling uses a fixed seed so a
// page reload shows the same interval for the same data.

export const DEFAULT_SEED = 20261224;

/** mulberry32: tiny deterministic PRNG, uniform in [0, 1). */
export function seededRandom(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function percentile(sorted: number[], q: number): number {
  if (sorted.length === 1) return sorted[0];
  const pos = q * (sorted.length - 1);
  const lo = Math.floor(pos);
  const hi = Math.ceil(pos);
  if (lo === hi) return sorted[lo];
  const frac = pos - lo;
  return sorted[lo] * (1 - frac) + sorted[hi] * frac;
}

export function median(values: number[]): number {
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

/** Paired bootstrap interval for skill = 1 - mean(ai) / mean(market). */
export function skillCi(
  ai: number[],
  market: number[],
  opts: { alpha?: number; resamples?: number; seed?: number } = {},
): [number, number] | null {
  const n = ai.length;
  if (n === 0 || n !== market.length) return null;
  const alpha = opts.alpha ?? 0.05;
  const resamples = opts.resamples ?? 1000;
  const rand = seededRandom(opts.seed ?? DEFAULT_SEED);
  const draws: number[] = [];
  for (let r = 0; r < resamples; r++) {
    let a = 0;
    let m = 0;
    for (let i = 0; i < n; i++) {
      const j = Math.floor(rand() * n);
      a += ai[j];
      m += market[j];
    }
    draws.push(m <= 1e-12 ? 0 : 1 - a / m);
  }
  draws.sort((x, y) => x - y);
  return [percentile(draws, alpha / 2), percentile(draws, 1 - alpha / 2)];
}

/**
 * Distribution-free ~95% interval for the median from order statistics. Needs no
 * resampling, so it stays cheap on thousands of rows inside a Worker.
 */
export function medianCi(values: number[]): [number, number] | null {
  const n = values.length;
  if (n === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const half = (1.959964 * Math.sqrt(n)) / 2;
  const lo = Math.max(0, Math.floor(n / 2 - half) - 1);
  const hi = Math.min(n - 1, Math.ceil(n / 2 + half));
  return [sorted[lo], sorted[hi]];
}

export function wilsonCi(successes: number, n: number, z = 1.959964): [number, number] | null {
  if (n <= 0) return null;
  const p = successes / n;
  const denom = 1 + (z * z) / n;
  const centre = (p + (z * z) / (2 * n)) / denom;
  const half = (z * Math.sqrt((p * (1 - p)) / n + (z * z) / (4 * n * n))) / denom;
  return [Math.max(0, centre - half), Math.min(1, centre + half)];
}

function logChoose(n: number, k: number): number {
  let s = 0;
  for (let i = 1; i <= k; i++) s += Math.log(n - k + i) - Math.log(i);
  return s;
}

/** Two-sided exact sign test for H0: median == 0. Zeros must already be dropped. */
export function signTestPValue(positives: number, negatives: number): number {
  const n = positives + negatives;
  if (n === 0) return 1;
  const k = Math.min(positives, negatives);
  let tail = 0;
  for (let i = 0; i <= k; i++) tail += Math.exp(logChoose(n, i) - n * Math.LN2);
  return Math.min(1, 2 * tail);
}

/** One-sided exact sign test for H0: median <= 0 against median > 0. */
export function signTestPValueGreater(positives: number, negatives: number): number {
  const n = positives + negatives;
  if (n === 0) return 1;
  let tail = 0;
  for (let i = positives; i <= n; i++) tail += Math.exp(logChoose(n, i) - n * Math.LN2);
  return Math.min(1, tail);
}

/** Which hypotheses survive Benjamini-Hochberg false-discovery control at level q. */
export function benjaminiHochberg(pvalues: number[], q = 0.05): boolean[] {
  const m = pvalues.length;
  const order = pvalues.map((_, i) => i).sort((a, b) => pvalues[a] - pvalues[b]);
  let cutoff = -1;
  order.forEach((idx, pos) => {
    if (pvalues[idx] <= (q * (pos + 1)) / m) cutoff = pos + 1;
  });
  const keep = new Array<boolean>(m).fill(false);
  order.forEach((idx, pos) => {
    if (pos + 1 <= cutoff) keep[idx] = true;
  });
  return keep;
}
