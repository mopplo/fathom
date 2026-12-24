"""Small, dependency-free statistics helpers.

Everything that resamples takes a fixed seed so a dashboard reload or a re-run of
the gate gives the same interval for the same data.
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Sequence

DEFAULT_RESAMPLES = 1000
DEFAULT_SEED = 20261224


def _percentile(sorted_values: Sequence[float], q: float) -> float:
    if not sorted_values:
        raise ValueError("empty sample")
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = q * (len(sorted_values) - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return sorted_values[lo]
    frac = pos - lo
    return sorted_values[lo] * (1 - frac) + sorted_values[hi] * frac


def median(values: Sequence[float]) -> float:
    ordered = sorted(values)
    n = len(ordered)
    if n == 0:
        raise ValueError("empty sample")
    mid = n // 2
    return ordered[mid] if n % 2 else (ordered[mid - 1] + ordered[mid]) / 2


def bootstrap_ci(
    n: int,
    stat: Callable[[list[int]], float],
    *,
    alpha: float = 0.05,
    resamples: int = DEFAULT_RESAMPLES,
    seed: int = DEFAULT_SEED,
) -> tuple[float, float]:
    """Percentile interval of `stat` over index resamples drawn with replacement."""
    if n <= 0:
        raise ValueError("empty sample")
    rng = random.Random(seed)
    draws = sorted(
        stat([rng.randrange(n) for _ in range(n)]) for _ in range(max(1, resamples))
    )
    return _percentile(draws, alpha / 2), _percentile(draws, 1 - alpha / 2)


def skill_ci(
    brier_ai: Sequence[float],
    brier_market: Sequence[float],
    *,
    alpha: float = 0.05,
    resamples: int = DEFAULT_RESAMPLES,
    seed: int = DEFAULT_SEED,
) -> tuple[float, float] | None:
    """Paired bootstrap interval for skill = 1 - mean(brier_ai) / mean(brier_market).

    Samples are resampled as (ai, market) pairs so the market baseline moves with the
    markets that were drawn, instead of being treated as a fixed number.
    """
    if len(brier_ai) != len(brier_market):
        raise ValueError("paired samples must have equal length")
    n = len(brier_ai)
    if n == 0:
        return None

    def stat(idx: list[int]) -> float:
        ai = sum(brier_ai[i] for i in idx)
        mkt = sum(brier_market[i] for i in idx)
        if mkt <= 1e-12:
            return 0.0
        return 1.0 - ai / mkt

    return bootstrap_ci(n, stat, alpha=alpha, resamples=resamples, seed=seed)


def median_ci(
    values: Sequence[float],
    *,
    alpha: float = 0.05,
    resamples: int = DEFAULT_RESAMPLES,
    seed: int = DEFAULT_SEED,
) -> tuple[float, float] | None:
    if not values:
        return None
    data = list(values)
    return bootstrap_ci(
        len(data),
        lambda idx: median([data[i] for i in idx]),
        alpha=alpha,
        resamples=resamples,
        seed=seed,
    )


def wilson_ci(successes: int, n: int, *, z: float = 1.959964) -> tuple[float, float] | None:
    if n <= 0:
        return None
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def sign_test_pvalue(positives: int, negatives: int) -> float:
    """Two-sided exact binomial p-value for H0: median == 0 (zeros are dropped)."""
    n = positives + negatives
    if n == 0:
        return 1.0
    k = min(positives, negatives)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2**n
    return min(1.0, 2 * tail)


def benjamini_hochberg(pvalues: Sequence[float], *, q: float = 0.05) -> list[bool]:
    """Which hypotheses survive false-discovery-rate control at level `q`."""
    m = len(pvalues)
    order = sorted(range(m), key=lambda i: pvalues[i])
    cutoff = -1
    for rank, idx in enumerate(order, start=1):
        if pvalues[idx] <= q * rank / m:
            cutoff = rank
    keep = [False] * m
    for rank, idx in enumerate(order, start=1):
        if rank <= cutoff:
            keep[idx] = True
    return keep
