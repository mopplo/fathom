from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal

from fathom.core.fees import polymarket_fee, research_fee_rate
from fathom.research.stats import skill_ci

CalibrationStatus = Literal[
    "cold_start",
    "blocked_negative_skill",
    "blocked_uncertain",
    "blocked_unprofitable",
    "calibrated",
]

MIN_TRADING_SAMPLES = 100


def shadow_trade_returns(rows: Iterable[Mapping[str, Any]], min_edge: float = 0.08) -> list[float]:
    """Equal-stake research-only YES returns, matching the dashboard calculation."""
    out: list[float] = []
    for r in rows:
        outcome = str(r.get("outcome") or "").lower()
        if outcome not in {"yes", "no"} or r.get("p") is None or r.get("m") is None:
            continue
        p, m = float(r["p"]), float(r["m"])
        if not 0.0 < m < 1.0:
            continue
        spread = r.get("spread")
        half_spread = 0.015
        if spread is not None:
            s = float(spread)
            if 0.0 <= s < float("inf"):
                half_spread = s / 2.0
        price = m + half_spread
        stored = r.get("fee_rate")
        rate = float(stored) if stored is not None else research_fee_rate(r)
        entry = price + polymarket_fee(1.0, price, rate)
        if entry >= 1.0 or p - entry < min_edge - 1e-12:
            continue
        out.append((1.0 if outcome == "yes" else 0.0) / entry - 1.0)
    return out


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
        if self.overall.weight <= 0.0 or self.overall.status != "calibrated":
            return 0.0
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
    min_samples: int = MIN_TRADING_SAMPLES,
    prior_n: float = 30.0,
    skill_ref: float = 0.10,
) -> CalibrationSummary:
    """Summarize AI vs market Brier scores into an empirical shrinkage weight.

    When `n < min_samples`, returns `cold_start` with weight 0.0.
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
            weight=0.0,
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
            weight=0.0,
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


def _forecast_order(r: Mapping[str, Any]) -> tuple[float, int]:
    at = r.get("forecast_created_at") or r.get("created_at")
    ts = float("inf")
    if isinstance(at, datetime):
        ts = (at if at.tzinfo else at.replace(tzinfo=UTC)).timestamp()
    elif isinstance(at, str) and at:
        try:
            parsed = datetime.fromisoformat(at.replace("Z", "+00:00"))
            ts = (parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)).timestamp()
        except ValueError:
            pass
    return ts, int(r.get("forecast_id") or 0)


def dedupe_calibration_rows(rows: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Keep the earliest settled forecast per prompt version and market."""
    materialized = list(rows)
    first: dict[tuple[str, str, str], int] = {}
    for i in sorted(range(len(materialized)), key=lambda idx: _forecast_order(materialized[idx])):
        r = materialized[i]
        mid = str(r.get("market_id") or "")
        if not mid:
            continue
        version = str(r.get("prompt_version") or "unknown")
        model = "" if version.startswith("v0.2.") else str(r.get("model") or "")
        first.setdefault((version, model, mid), i)
    kept = set(first.values())
    return [r for i, r in enumerate(materialized) if not r.get("market_id") or i in kept]


def build_calibration_profile(
    rows: Iterable[Mapping[str, Any]],
    *,
    min_samples: int = MIN_TRADING_SAMPLES,
    prior_n: float = 30.0,
    skill_ref: float = 0.10,
) -> CalibrationProfile:
    materialized = dedupe_calibration_rows(rows)
    def gated(items: list[Mapping[str, Any]]) -> CalibrationSummary:
        summary = summarize_calibration(
            items,
            min_samples=min_samples,
            prior_n=prior_n,
            skill_ref=skill_ref,
        )
        if summary.status == "calibrated" and sum(shadow_trade_returns(items)) <= 0.0:
            return replace(summary, weight=0.0, status="blocked_unprofitable")
        return summary

    overall = gated(materialized)
    buckets: dict[str, list[Mapping[str, Any]]] = {}
    for r in materialized:
        cat = str(r.get("category") or "").strip().lower()
        if cat:
            buckets.setdefault(cat, []).append(r)
    by_cat = {cat: gated(items) for cat, items in buckets.items()}
    if overall.weight <= 0.0:
        by_cat = {
            cat: replace(summary, weight=0.0, status=overall.status)
            if summary.status == "calibrated"
            else replace(summary, weight=0.0)
            for cat, summary in by_cat.items()
        }
    return CalibrationProfile(overall=overall, by_category=by_cat)
