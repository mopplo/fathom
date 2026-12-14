"""Backward-compatible wrappers around the v0.3 exec layer."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import psycopg

from fathom.core.config import Settings
from fathom.db import repos
from fathom.exec.costs import apply_fill_costs
from fathom.exec.engine import ExecutionEngine
from fathom.exec.strategies.cex_ma import ma_crossover_target, sma
from fathom.exec.types import Signal

Side = Literal["flat", "long"]

__all__ = [
    "PaperEngine",
    "PaperSignal",
    "apply_fill_costs",
    "ma_crossover_signal",
    "sma",
]


@dataclass(frozen=True)
class PaperSignal:
    symbol: str
    target: Side
    price: float


def ma_crossover_signal(
    symbol: str,
    closes: list[float],
    *,
    fast: int,
    slow: int,
) -> PaperSignal | None:
    crossed = ma_crossover_target(closes, fast=fast, slow=slow)
    if crossed is None:
        return None
    target, price = crossed
    return PaperSignal(symbol=symbol, target=target, price=price)


class PaperEngine:
    """Legacy API; prefer fathom.exec.ExecutionEngine."""

    def __init__(self, conn: psycopg.Connection, settings: Settings) -> None:
        self.conn = conn
        self.settings = settings
        self._engine = ExecutionEngine(conn, settings)

    def apply_signal(self, signal: PaperSignal) -> dict[str, Any] | None:
        if signal.target == "long":
            notional = self.settings.paper_notional_usd
            qty = notional / signal.price if signal.price else 0.0
            side: Literal["buy", "sell"] = "buy"
        else:
            pos = repos.get_exec_position(
                self.conn, self.settings.strategy_cex_paper, signal.symbol, "paper"
            )
            if not pos or float(pos["qty"]) <= 0:
                legacy = repos.get_paper_position(
                    self.conn, signal.symbol, self.settings.strategy_cex_paper
                )
                if not legacy or float(legacy["qty"]) <= 0:
                    return None
                qty = float(legacy["qty"])
            else:
                qty = float(pos["qty"])
            notional = qty * signal.price
            side = "sell"

        sig = Signal(
            strategy=self.settings.strategy_cex_paper,
            lane="CRYPTO",
            venue="cex_spot",
            symbol_or_market=signal.symbol,
            target="long" if signal.target == "long" else "flat",
            side=side,
            price=signal.price,
            qty=qty,
            notional_usd=notional,
            signal_key=f"legacy:{signal.symbol}:{signal.target}:{signal.price:.8f}",
            quote_age_s=0.0,
        )
        result = self._engine.process_signal(sig, force_mode="paper")
        if result.get("status") != "filled":
            return None
        return {
            "action": "buy" if side == "buy" else "sell",
            "symbol": signal.symbol,
            "qty": result.get("qty"),
            "price": result.get("price"),
        }
