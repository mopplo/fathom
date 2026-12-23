from __future__ import annotations

import pytest

from fathom.research.calibration import (
     build_calibration_profile,
    shrink_probability,
    summarize_calibration,
)


def test_negative_skill_shrinks_weight_to_zero():
    rows = [{"brier_ai": 0.226, "brier_market": 0.193, "category": "sports"} for _ in range(66)]
    summary = summarize_calibration(rows)
    assert summary.n == 66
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


def test_cold_start_under_min_samples_keeps_paper_weight():
    rows = [{"brier_ai": 0.25, "brier_market": 0.20} for _ in range(4)]
    summary = summarize_calibration(rows, min_samples=10)
    assert summary.n == 4
    assert summary.status == "cold_start"
    assert summary.weight == 1.0


def test_category_profile_overrides_global_when_category_has_enough_samples():
    rows = [
        *[{"brier_ai": 0.24, "brier_market": 0.19, "category": "crypto"} for _ in range(20)],
        *[{"brier_ai": 0.16, "brier_market": 0.20, "category": "politics"} for _ in range(30)],
    ]
    profile = build_calibration_profile(rows, min_samples=10)
    assert profile.weight_for("crypto") == 0.0
    assert profile.weight_for("politics") > 0.0
    # Unknown category falls back to global summary
    assert profile.weight_for("weather") == pytest.approx(profile.overall.weight)
