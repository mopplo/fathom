from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from fathom.research.stats import skill_ci

CalibrationStatus = Literal[
    "cold_start", "blocked_negative_skill", "blocked_uncertain", "calibrated"
]


@dataclass(frozen=True)
class CalibrationSummary:
    n: int
    mean_brier_ai: float | None
    mean_brier_market: float | None
    skill: float | None
    weight: float
    status: CalibrationStatus
    skill_ci_low: float | None = None
    skill_ci_high: float | None = None


@dataclass(frozen=True)
class CalibrationProfile:
    overall: CalibrationSummary
    by_category: dict[str, CalibrationSummary]

    def weight_for(self, category: str | None = None) -> float:
        if category:
            key = category.strip().lower()
            cat = self.by_category.get(key)
            if cat is not None and cat.status != "cold_start":
                return cat.weight
        return self.overall.weight


def shrink_probability(p_raw: float, m: float, weight: float) -> float:
    """Shrink AI probability `p_raw` toward market baseline `m` by `weight` in [0, 1]."""
    w = max(0.0, min(1.0, float(weight)))
    cal = float(m) + w * (float(p_raw) - float(m))
    return max(0.0, min(1.0, cal))


def summarize_calibration(
    rows: Iterable[Mapping[str, Any]],
    *,
    min_samples: int = 10,
    prior_n: float = 30.0,
    skill_ref: float = 0.10,
) -> CalibrationSummary:
    """Summarize AI vs market Brier scores into an empirical shrinkage weight.

    When `n < min_samples`, returns `cold_start` with weight 1.0 so paper trials can
    accumulate initial positions while `scan` gathers settled outcomes.
    Once `n >= min_samples`, if `mean_brier_ai >= mean_brier_market` (`skill <= 0`),
    weight collapses to 0.0 (`blocked_negative_skill`), preventing uncalibrated edge trades.
    A positive point estimate is not enough: the 95% paired-bootstrap interval of the skill
    must also sit above zero, otherwise the weight is 0.0 (`blocked_uncertain`).
    """
    valid: list[tuple[float, float]] = []
    for r in rows:
        ba = r.get("brier_ai")
        bm = r.get("brier_market")
        if ba is None or bm is None:
            continue
        valid.append((float(ba), float(bm)))

    n = len(valid)
    ci = skill_ci([x for x, _ in valid], [y for _, y in valid])
    ci_low, ci_high = ci if ci else (None, None)
    if n == 0:
        return CalibrationSummary(
            n=0,
            mean_brier_ai=None,
            mean_brier_market=None,
            skill=None,
            weight=1.0,
            status="cold_start",
        )

    mean_ai = sum(x for x, _ in valid) / n
    mean_mkt = sum(y for _, y in valid) / n
    skill = (1.0 - mean_ai / mean_mkt) if mean_mkt > 1e-9 else (0.0 if mean_ai > 0 else 1.0)

    if n < min_samples:
        return CalibrationSummary(
            n=n,
            mean_brier_ai=mean_ai,
            mean_brier_market=mean_mkt,
            skill=skill,
            weight=1.0,
            status="cold_start",
            skill_ci_low=ci_low,
            skill_ci_high=ci_high,
        )

    if skill <= 0.0:
        return CalibrationSummary(
            n=n,
            mean_brier_ai=mean_ai,
            mean_brier_market=mean_mkt,
            skill=skill,
            weight=0.0,
            status="blocked_negative_skill",
            skill_ci_low=ci_low,
            skill_ci_high=ci_high,
        )

    if ci_low is None or ci_low <= 0.0:
        return CalibrationSummary(
            n=n,
            mean_brier_ai=mean_ai,
            mean_brier_market=mean_mkt,
            skill=skill,
            weight=0.0,
            status="blocked_uncertain",
            skill_ci_low=ci_low,
            skill_ci_high=ci_high,
        )

    skill_factor = min(1.0, skill / max(1e-6, skill_ref))
    sample_factor = n / (n + max(0.0, prior_n))
    weight = max(0.0, min(1.0, skill_factor * sample_factor))
    return CalibrationSummary(
        n=n,
        mean_brier_ai=mean_ai,
        mean_brier_market=mean_mkt,
        skill=skill,
        weight=weight,
        status="calibrated",
        skill_ci_low=ci_low,
        skill_ci_high=ci_high,
    )


def build_calibration_profile(
    rows: Iterable[Mapping[str, Any]],
    *,
    min_samples: int = 10,
    prior_n: float = 30.0,
    skill_ref: float = 0.10,
) -> CalibrationProfile:
    materialized = list(rows)
    overall = summarize_calibration(
        materialized,
        min_samples=min_samples,
        prior_n=prior_n,
        skill_ref=skill_ref,
    )
    buckets: dict[str, list[Mapping[str, Any]]] = {}
    for r in materialized:
        cat = str(r.get("category") or "").strip().lower()
        if cat:
            buckets.setdefault(cat, []).append(r)
    by_cat = {
        cat: summarize_calibration(
            items,
            min_samples=min_samples,
            prior_n=prior_n,
            skill_ref=skill_ref,
        )
        for cat, items in buckets.items()
    }
    return CalibrationProfile(overall=overall, by_category=by_cat)
