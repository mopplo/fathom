from __future__ import annotations

from typing import Literal


def apply_fill_costs(
    *,
    side: Literal["buy", "sell"],
    price: float,
    qty: float,
    fee_rate: float,
    slippage_bps: float,
) -> tuple[float, float, float]:
    """Return (fill_price, fee_usd, slippage_usd)."""
    slip = price * (slippage_bps / 10_000.0)
    if side == "buy":
        fill = price + slip
    else:
        fill = price - slip
    notional = fill * qty
    fee = notional * fee_rate
    return fill, fee, slip * qty
