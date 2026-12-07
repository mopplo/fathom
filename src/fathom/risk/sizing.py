from __future__ import annotations

from fathom.core.models import RiskDecision


def fractional_kelly(p: float, m: float, fraction: float) -> float:
    """Kelly fraction for buying YES at price m with true prob p.

    Edge b = (1 - m) / m payout odds; f* = (p*(b+1) - 1) / b = (p - m) / (1 - m)
    """
    if m <= 0 or m >= 1:
        return 0.0
    if p <= m:
        return 0.0
    full = (p - m) / (1.0 - m)
    return max(0.0, full * fraction)


def evaluate_risk(
    *,
    p: float,
    market_price: float,
    bankroll_usd: float,
    open_exposure_usd: float,
    kelly_fraction: float,
    max_risk_per_trade_pct: float,
    max_total_exposure_pct: float,
    max_unresolved_exposure_pct: float,
) -> RiskDecision:
    if bankroll_usd <= 0:
        return RiskDecision(allow=False, size_usd=0.0, reason="bankroll_non_positive")
    if not (0.0 <= p <= 1.0) or not (0.0 < market_price < 1.0):
        return RiskDecision(allow=False, size_usd=0.0, reason="invalid_probabilities")
    if p <= market_price:
        return RiskDecision(allow=False, size_usd=0.0, reason="no_edge")

    kelly = fractional_kelly(p, market_price, kelly_fraction)
    if kelly <= 0:
        return RiskDecision(allow=False, size_usd=0.0, reason="kelly_non_positive")

    # Max loss if YES bought at m and resolves NO ≈ notional * m roughly for share cost;
    # size so that worst-case share cost <= max_risk_per_trade.
    max_risk_usd = bankroll_usd * max_risk_per_trade_pct
    size_by_kelly = bankroll_usd * kelly
    # Cap by max risk: if price is m, capital at risk ~ size
    size = min(size_by_kelly, max_risk_usd)

    max_total = bankroll_usd * max_total_exposure_pct
    max_unresolved = bankroll_usd * max_unresolved_exposure_pct
    room_total = max_total - open_exposure_usd
    room_unresolved = max_unresolved - open_exposure_usd
    room = min(room_total, room_unresolved)
    if room <= 0:
        return RiskDecision(allow=False, size_usd=0.0, reason="exposure_cap")

    size = min(size, room)
    if size < 1.0:
        return RiskDecision(allow=False, size_usd=0.0, reason="size_below_minimum")

    return RiskDecision(allow=True, size_usd=round(size, 2), reason="ok")
