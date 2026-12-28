from __future__ import annotations

import json
import math
from collections.abc import Mapping
from typing import Any

# Highest standard Polymarket taker rate; used only for research when history lacks fee data.
CONSERVATIVE_POLYMARKET_RATE = 0.05


def polymarket_fee(shares: float, price: float, rate: float) -> float:
    """Polymarket taker fee in USDC."""
    return shares * rate * price * (1.0 - price)


def polymarket_fee_rate(raw: Any) -> float | None:
    """Return the market's taker fee rate, or None when the market data does not say."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return None
    if not isinstance(raw, Mapping):
        return None
    enabled = raw.get("feesEnabled")
    if enabled is False:
        return 0.0
    schedule = raw.get("feeSchedule")
    if isinstance(schedule, str):
        try:
            schedule = json.loads(schedule)
        except ValueError:
            return None
    if not isinstance(schedule, Mapping):
        return None
    try:
        rate = float(schedule["rate"])
        exponent = float(schedule.get("exponent", 1))
    except (KeyError, TypeError, ValueError):
        return None
    if not math.isfinite(rate) or rate < 0 or exponent != 1:
        return None
    return rate


def research_fee_rate(row: Mapping[str, Any]) -> float:
    rate = polymarket_fee_rate(row.get("fee_data"))
    return CONSERVATIVE_POLYMARKET_RATE if rate is None else rate
