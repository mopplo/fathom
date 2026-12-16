from __future__ import annotations

from collections.abc import Callable

from fathom.exec.strategies.cex_ma import collect_cex_ma_signals
from fathom.exec.strategies.pred_edge import collect_pred_edge_signals
from fathom.exec.types import Signal

StrategyFn = Callable[..., list[Signal]]

REGISTRY: dict[str, StrategyFn] = {
    "cex_ma": collect_cex_ma_signals,
    "cex_ma_paper": collect_cex_ma_signals,
    "pred_edge": collect_pred_edge_signals,
    "pred_edge_paper": collect_pred_edge_signals,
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
