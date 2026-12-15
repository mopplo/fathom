from __future__ import annotations


def brier_score(prob: float, outcome_yes: bool) -> float:
    y = 1.0 if outcome_yes else 0.0
    return (prob - y) ** 2


def trade_pnl(
    side: str, price: float, qty: float, fee_usd: float, outcome: str
) -> float:
    """PnL for a binary share: payout 1 if side matches outcome, else 0."""
    won = (side == "yes" and outcome == "yes") or (side == "no" and outcome == "no")
    payout = qty if won else 0.0
    return payout - price * qty - fee_usd


def calibration_bucket(prob: float, bucket_width: float = 0.1) -> str:
    if bucket_width <= 0:
        raise ValueError("bucket_width must be positive")
    lo = int(prob / bucket_width) * bucket_width
    hi = min(1.0, lo + bucket_width)
    return f"{lo:.1f}-{hi:.1f}"
