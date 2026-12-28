from __future__ import annotations

import pytest

from fathom.research.calibration import (
     build_calibration_profile,
    shrink_probability,
    summarize_calibration,
)


def test_negative_skill_shrinks_weight_to_zero():
    rows = [{"brier_ai": 0.226, "brier_market": 0.193, "category": "sports"} for _ in range(100)]
    summary = summarize_calibration(rows)
    assert summary.n == 100
    assert summary.skill is not None and summary.skill < 0
    assert summary.weight == 0.0
    assert summary.status == "blocked_negative_skill"
    assert shrink_probability(0.83, 0.705, summary.weight) == pytest.approx(0.705)


def test_positive_skill_scales_smoothly_with_sample_size():
    rows = [{"brier_ai": 0.175, "brier_market": 0.200, "category": "politics"} for _ in range(120)]
    summary = summarize_calibration(rows)
    assert summary.n == 120
    assert summary.skill == pytest.approx(0.125)
    # skill_factor = min(1, 0.125 / 0.10) = 1.0; sample_factor = 120 / (120 + 30) = 0.8
    assert summary.weight == pytest.approx(0.8)
    assert summary.status == "calibrated"
    assert shrink_probability(0.70, 0.50, summary.weight) == pytest.approx(0.66)


def test_cold_start_under_min_samples_blocks_trading():
    rows = [{"brier_ai": 0.25, "brier_market": 0.20} for _ in range(4)]
    summary = summarize_calibration(rows, min_samples=10)
    assert summary.n == 4
    assert summary.status == "cold_start"
    assert summary.weight == 0.0


WIN = {"p": 0.8, "m": 0.5, "spread": 0.02, "outcome": "yes"}
LOSS = {"p": 0.8, "m": 0.5, "spread": 0.02, "outcome": "no"}


def test_category_profile_overrides_global_when_category_has_enough_samples():
    rows = [
        *[
            {"brier_ai": 0.24, "brier_market": 0.19, "category": "crypto", **WIN}
            for _ in range(100)
        ],
        *[
            {"brier_ai": 0.10, "brier_market": 0.20, "category": "politics", **WIN}
            for _ in range(200)
        ],
    ]
    profile = build_calibration_profile(rows)
    assert profile.overall.weight > 0.0
    assert profile.weight_for("crypto") == 0.0
    assert profile.weight_for("politics") > 0.0
    # Unknown category falls back to global summary
    assert profile.weight_for("weather") == pytest.approx(profile.overall.weight)


def test_new_version_cannot_trade_before_100_independent_markets():
    rows = [
        {"market_id": f"m{i}", "prompt_version": "v0.2.0", "brier_ai": 0.1,
         "brier_market": 0.2, "category": "sports", **WIN}
        for i in range(99)
    ]
    profile = build_calibration_profile(rows + rows)
    assert profile.overall.n == 99
    assert profile.overall.status == "cold_start"
    assert profile.weight_for("sports") == 0.0
    rows.append({**rows[0], "market_id": "m99"})
    assert build_calibration_profile(rows).weight_for("sports") > 0.0


def test_category_cannot_trade_when_overall_gate_fails():
    rows = [
        *[
            {"brier_ai": 0.1, "brier_market": 0.2, "category": "politics", **WIN}
            for _ in range(100)
        ],
        *[
            {"brier_ai": 0.6, "brier_market": 0.2, "category": "crypto", **LOSS}
            for _ in range(100)
        ],
    ]
    profile = build_calibration_profile(rows)
    assert profile.overall.weight == 0.0
    assert profile.weight_for("politics") == 0.0


def test_unprofitable_hypothetical_trades_block_trading():
    rows = [{"brier_ai": 0.1, "brier_market": 0.2, **LOSS} for _ in range(100)]
    profile = build_calibration_profile(rows)
    assert profile.overall.status == "blocked_unprofitable"
    assert profile.overall.weight == 0.0


def test_positive_but_noisy_skill_is_blocked_until_interval_clears_zero():
    import random

    rng = random.Random(3)
    market = [0.15 + rng.random() * 0.1 for _ in range(30)]
    # Mean AI Brier is slightly better than the market, but pair-by-pair it is noise.
    ai = [m + rng.uniform(-0.12, 0.12) for m in market]
    shift = (sum(ai) - sum(market)) / len(ai) + 0.004
    ai = [a - shift for a in ai]
    rows = [{"brier_ai": a, "brier_market": m} for a, m in zip(ai, market, strict=True)]
    summary = summarize_calibration(rows, min_samples=10)
    assert summary.skill is not None and summary.skill > 0
    assert summary.skill_ci_low is not None and summary.skill_ci_low <= 0
    assert summary.status == "blocked_uncertain"
    assert summary.weight == 0.0


def test_clear_edge_reports_interval_above_zero():
    rows = [{"brier_ai": 0.175, "brier_market": 0.200} for _ in range(120)]
    summary = summarize_calibration(rows)
    assert summary.skill_ci_low == pytest.approx(0.125)
    assert summary.skill_ci_high == pytest.approx(0.125)


def test_profile_dedupes_to_earliest_forecast_per_version_and_market():
    rows = [
        {
            "market_id": "a",
            "prompt_version": "v0.2.0",
            "model": "second",
            "forecast_id": 2,
            "forecast_created_at": "2026-12-02T00:00:00Z",
            "brier_ai": 0.9,
            "brier_market": 0.2,
        },
        {
            "market_id": "a",
            "prompt_version": "v0.2.0",
            "model": "first",
            "forecast_id": 1,
            "forecast_created_at": "2026-12-01T00:00:00Z",
            "brier_ai": 0.1,
            "brier_market": 0.2,
        },
        {
            "market_id": "a",
            "prompt_version": "v0.1.0",
            "model": "first",
            "forecast_id": 3,
            "forecast_created_at": "2026-12-03T00:00:00Z",
            "brier_ai": 0.3,
            "brier_market": 0.2,
        },
    ]
    profile = build_calibration_profile(rows)
    assert profile.overall.n == 2
    assert profile.overall.mean_brier_ai == pytest.approx(0.2)
