from __future__ import annotations

import random

import pytest

from fathom.research.stats import (
    benjamini_hochberg,
    median,
    median_ci,
    sign_test_pvalue,
    skill_ci,
    wilson_ci,
)


def test_median_even_and_odd():
    assert median([3, 1, 2]) == 2
    assert median([4, 1, 3, 2]) == 2.5


def test_skill_ci_is_reproducible_with_fixed_seed():
    rng = random.Random(1)
    ai = [rng.random() * 0.4 for _ in range(60)]
    mkt = [rng.random() * 0.4 for _ in range(60)]
    assert skill_ci(ai, mkt) == skill_ci(ai, mkt)


def test_skill_ci_collapses_for_constant_samples():
    lo, hi = skill_ci([0.175] * 40, [0.200] * 40) or (0, 0)
    assert lo == pytest.approx(0.125)
    assert hi == pytest.approx(0.125)


def test_skill_ci_straddles_zero_for_noise_and_excludes_it_for_real_edge():
    rng = random.Random(7)
    market = [0.15 + rng.random() * 0.1 for _ in range(80)]
    noisy_ai = market[:]
    rng.shuffle(noisy_ai)  # same mean as the market, no pairing: skill is exactly 0
    lo, hi = skill_ci(noisy_ai, market) or (0, 0)
    assert lo < 0 < hi

    better_ai = [m * 0.7 + rng.uniform(-0.01, 0.01) for m in market]
    lo, hi = skill_ci(better_ai, market) or (0, 0)
    assert lo > 0


def test_skill_ci_coverage_on_known_distribution():
    """Truth: E[ai]=0.20, E[mkt]=0.20 so skill=0. A 90% interval should cover it ~90%."""
    rng = random.Random(11)
    covered = 0
    trials = 120
    for t in range(trials):
        ai = [rng.uniform(0.0, 0.4) for _ in range(50)]
        mkt = [rng.uniform(0.0, 0.4) for _ in range(50)]
        lo, hi = skill_ci(ai, mkt, alpha=0.10, resamples=300, seed=t) or (1, 1)
        covered += lo <= 0 <= hi
    assert covered / trials > 0.8


def test_skill_ci_empty_and_mismatch():
    assert skill_ci([], []) is None
    with pytest.raises(ValueError):
        skill_ci([0.1], [0.1, 0.2])


def test_median_ci_brackets_the_median():
    values = [-0.2, -0.1, -0.1, 0.0, 0.05, 0.1, 0.3, 3.0]
    lo, hi = median_ci(values) or (0, 0)
    assert lo <= median(values) <= hi
    assert median_ci([]) is None


def test_wilson_interval():
    lo, hi = wilson_ci(5, 10) or (0, 0)
    assert lo == pytest.approx(0.2366, abs=1e-3)
    assert hi == pytest.approx(0.7634, abs=1e-3)
    assert wilson_ci(0, 0) is None
    lo, hi = wilson_ci(0, 20) or (1, 0)
    assert lo == 0.0 and hi < 0.2


def test_sign_test():
    assert sign_test_pvalue(0, 0) == 1.0
    assert sign_test_pvalue(5, 5) == 1.0
    assert sign_test_pvalue(9, 1) == pytest.approx(0.021484375)
    assert sign_test_pvalue(0, 10) == pytest.approx(2 / 1024)


def test_benjamini_hochberg_controls_discoveries():
    # Raw p < 0.05 but only the smallest survive once there are many tests.
    p = [0.001, 0.008, 0.039, 0.041, 0.2, 0.9]
    assert benjamini_hochberg(p, q=0.05) == [True, True, False, False, False, False]
    assert benjamini_hochberg([0.04], q=0.05) == [True]
    assert benjamini_hochberg([], q=0.05) == []
