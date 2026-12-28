from __future__ import annotations

from dataclasses import dataclass

from fathom.core.config import Settings
from fathom.core.fees import polymarket_fee
from fathom.risk.sizing import evaluate_risk
from fathom.strategy.view import View


@dataclass(frozen=True)
class SizerConfig:
    """Shared sizing inputs for scan notifications and order targets."""

    kelly_fraction: float = 0.1
    fee_rate: float = 0.0
    bankroll_usd: float = 500.0
    max_risk_per_trade_pct: float = 0.02
    max_total_exposure_pct: float = 0.6
    max_unresolved_exposure_pct: float = 0.5
    max_notional_usd: float = 25.0
    min_edge: float = 0.08
    max_spread: float = 0.08
    min_liquidity: float = 2000.0
    min_hours: float = 24.0
    vol_target: float = 0.0
    sleeve_usd: float = 50.0

    @classmethod
    def from_settings(cls, settings: Settings) -> SizerConfig:
        return cls(
            kelly_fraction=settings.kelly_fraction,
            bankroll_usd=settings.bankroll_usd,
            max_risk_per_trade_pct=settings.max_risk_per_trade_pct,
            max_total_exposure_pct=settings.max_total_exposure_pct,
            max_unresolved_exposure_pct=settings.max_unresolved_exposure_pct,
            max_notional_usd=settings.pred_edge_max_notional_usd,
            min_edge=settings.pred_edge_min,
            max_spread=settings.max_spread,
            min_liquidity=settings.min_liquidity,
            min_hours=settings.pred_edge_min_hours,
            sleeve_usd=settings.paper_notional_usd,
        )


@dataclass(frozen=True)
class TargetPosition:
    instrument: str
    qty: float
    limit_price: float
    reason: str
    notional_usd: float = 0.0
    event_key: str | None = None


@dataclass(frozen=True)
class SizeDecision:
    allow: bool
    size_usd: float
    qty: float
    limit_price: float
    reason: str
    target: TargetPosition | None = None


def edge_after_cost(p: float, market_price: float, spread: float | None, fee_rate: float) -> float:
    half_spread = (float(spread) if spread is not None else 0.0) / 2.0
    return p - market_price - half_spread - fee_rate


def _reject(reason: str, price: float = 0.0) -> SizeDecision:
    return SizeDecision(allow=False, size_usd=0.0, qty=0.0, limit_price=price, reason=reason)


def size_probability(
    view: View,
    *,
    config: SizerConfig,
    open_exposure_usd: float,
    event_exposure_usd: float = 0.0,
) -> SizeDecision:
    """Turn a probability view into a YES target. Same function for scan and exec."""
    if view.kind != "probability":
        return _reject("not_probability")
    m = float(view.meta.get("m") or 0.0)
    spread = view.meta.get("spread")
    spread_f = float(spread) if spread is not None else None
    if spread_f is not None and spread_f > config.max_spread:
        return _reject("spread", m)
    liquidity = view.meta.get("liquidity")
    if liquidity is not None and float(liquidity) < config.min_liquidity:
        return _reject("liquidity", m)
    hours = view.meta.get("hours_to_end")
    if hours is None or float(hours) < config.min_hours:
        return _reject("hours", m)

    fee_per_share = config.fee_rate
    if "polymarket_fee_rate" in view.meta:
        rate = view.meta.get("polymarket_fee_rate")
        if rate is None:
            return _reject("fee_unavailable", m)
        entry = m + (spread_f or 0.0) / 2.0
        fee_per_share = polymarket_fee(1.0, entry, float(rate))

    net = edge_after_cost(view.value, m, spread_f, fee_per_share)
    if net < config.min_edge:
        return _reject("no_edge_after_cost", m)

    half_spread = (spread_f or 0.0) / 2.0
    m_eff = m + half_spread + fee_per_share
    if m_eff <= 0 or m_eff >= 1:
        return _reject("invalid_probabilities", m)

    risk = evaluate_risk(
        p=view.value,
        market_price=m_eff,
        bankroll_usd=config.bankroll_usd,
        open_exposure_usd=open_exposure_usd,
        kelly_fraction=config.kelly_fraction,
        max_risk_per_trade_pct=config.max_risk_per_trade_pct,
        max_total_exposure_pct=config.max_total_exposure_pct,
        max_unresolved_exposure_pct=config.max_unresolved_exposure_pct,
    )
    if not risk.allow or risk.size_usd <= 0:
        return _reject(risk.reason, m)

    max_event = config.bankroll_usd * config.max_unresolved_exposure_pct
    room = max_event - event_exposure_usd
    if room <= 0:
        return _reject("event_exposure", m)

    notional = min(risk.size_usd, config.max_notional_usd, room)
    if notional < 1.0:
        return _reject("size_below_minimum", m)

    qty = notional / m if m > 0 else 0.0
    target = TargetPosition(
        instrument=view.instrument,
        qty=qty,
        limit_price=m,
        reason="ok",
        notional_usd=round(notional, 2),
        event_key=view.event_key,
    )
    return SizeDecision(
        allow=True,
        size_usd=target.notional_usd,
        qty=qty,
        limit_price=m,
        reason="ok",
        target=target,
    )


def size_target_weight(
    view: View,
    *,
    price: float,
    volatility: float | None,
    sleeve_usd: float,
    vol_target: float,
) -> TargetPosition:
    """Scale a target weight by sleeve, and by vol_target/vol when volatility is known."""
    weight = max(0.0, view.value)
    reason = "weight"
    if volatility is not None and volatility > 0 and vol_target > 0:
        weight *= min(1.0, vol_target / volatility)
        reason = "vol_target"
    notional = max(0.0, sleeve_usd * weight)
    qty = notional / price if price > 0 else 0.0
    return TargetPosition(
        instrument=view.instrument,
        qty=qty,
        limit_price=price,
        reason=reason,
        notional_usd=notional,
        event_key=view.event_key,
    )
