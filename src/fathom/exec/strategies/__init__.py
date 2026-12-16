from __future__ import annotations

from collections.abc import Callable

from fathom.exec.strategies.cex_ma import collect_cex_ma_signals
from fathom.exec.strategies.funding_carry import FundingCarryStrategy
from fathom.exec.strategies.pred_edge import collect_pred_edge_signals
from fathom.exec.strategies.struct_arb import PredStructArbStrategy
from fathom.exec.strategies.tsmom import collect_tsmom_signals
from fathom.exec.types import Signal
from fathom.strategy.clock import SystemClock
from fathom.strategy.context import EmptyFeatures, StrategyContext
from fathom.strategy.marketdata import MemoryMarketData

StrategyFn = Callable[..., list]


def collect_struct_arb_signals(*, settings, features=None, **_kwargs) -> list[Signal]:
    ctx = StrategyContext(
        now=SystemClock().now(),
        data=MemoryMarketData(),
        positions={},
        features=features or EmptyFeatures(),
    )
    notional = min(10.0, float(settings.pred_edge_max_notional_usd))
    out: list[Signal] = []
    for view in PredStructArbStrategy().on_tick(ctx):
        if view.meta.get("side") != "buy":
            continue
        price = float(view.meta["price"])
        if price <= 0:
            continue
        market_id = str(view.meta["symbol"])
        out.append(
            Signal(
                strategy="pred_struct_arb",
                lane="PRED",
                venue="polymarket",
                symbol_or_market=market_id,
                target="yes",
                side="buy",
                price=price,
                qty=notional / price,
                notional_usd=notional,
                signal_key=f"struct:{view.event_key}:{market_id}:{price:.4f}",
                meta={
                    "event_key": view.event_key,
                    "event_members": [market_id],
                    "basket": True,
                    "strategy_version": view.meta.get("strategy_version", ""),
                },
            )
        )
    return out


def collect_funding_signals(*, settings, features=None, **_kwargs):
    ctx = StrategyContext(
        now=SystemClock().now(),
        data=MemoryMarketData(),
        positions={},
        features=features or EmptyFeatures(),
    )
    return FundingCarryStrategy(list(settings.paper_symbol_list)).on_tick(ctx)


REGISTRY: dict[str, StrategyFn] = {
    "cex_ma": collect_cex_ma_signals,
    "cex_ma_paper": collect_cex_ma_signals,
    "pred_edge": collect_pred_edge_signals,
    "pred_edge_paper": collect_pred_edge_signals,
    "crypto_tsmom_daily": collect_tsmom_signals,
    "pred_struct_arb": collect_struct_arb_signals,
    "crypto_funding_carry": collect_funding_signals,
}


def resolve_strategy(name: str) -> StrategyFn:
    if name not in REGISTRY:
        raise KeyError(f"unknown strategy: {name}")
    return REGISTRY[name]


def strategy_control_name(name: str) -> str:
    """Map CLI alias to exec_controls.strategy key."""
    from fathom.strategy.registry import find_spec

    spec = find_spec(name)
    if spec is not None:
        return spec.control
    return name
