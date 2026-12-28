from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from fathom.research.calibration import MIN_TRADING_SAMPLES, dedupe_calibration_rows


def pred_stop_decision(rows: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Decide once, using the first 100 independent markets to settle."""
    unique = dedupe_calibration_rows(rows)
    valid = [
        r
        for r in unique
        if r.get("brier_ai") is not None and r.get("brier_market") is not None
    ]

    def settled(r: Mapping[str, Any]) -> tuple[str, int]:
        at = r.get("settled_at") or r.get("forecast_created_at") or ""
        return str(at), int(r.get("forecast_id") or 0)

    valid.sort(key=settled)
    n = len(valid)
    if n < MIN_TRADING_SAMPLES:
        return {"stopped": False, "n": n, "skill": None}
    first = valid[:MIN_TRADING_SAMPLES]
    ai = sum(float(r["brier_ai"]) for r in first)
    market = sum(float(r["brier_market"]) for r in first)
    skill = 1.0 - ai / market if market > 1e-12 else 0.0
    return {"stopped": skill <= 0.0, "n": n, "skill": skill}
