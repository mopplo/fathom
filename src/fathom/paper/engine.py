from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import psycopg

from fathom.core.config import Settings
from fathom.db import repos

Side = Literal["flat", "long"]


@dataclass(frozen=True)
class PaperSignal:
    symbol: str
    target: Side
    price: float


def sma(values: list[float], window: int) -> float | None:
    if window <= 0 or len(values) < window:
        return None
    chunk = values[-window:]
    return sum(chunk) / window


def ma_crossover_signal(
    symbol: str,
    closes: list[float],
    *,
    fast: int,
    slow: int,
) -> PaperSignal | None:
    if len(closes) < slow + 1:
        return None
    fast_now = sma(closes, fast)
    slow_now = sma(closes, slow)
    fast_prev = sma(closes[:-1], fast)
    slow_prev = sma(closes[:-1], slow)
    if None in (fast_now, slow_now, fast_prev, slow_prev):
        return None
    assert fast_now is not None and slow_now is not None
    assert fast_prev is not None and slow_prev is not None
    price = closes[-1]
    was_below = fast_prev <= slow_prev
    now_above = fast_now > slow_now
    was_above = fast_prev >= slow_prev
    now_below = fast_now < slow_now
    if was_below and now_above:
        return PaperSignal(symbol=symbol, target="long", price=price)
    if was_above and now_below:
        return PaperSignal(symbol=symbol, target="flat", price=price)
    return None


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


class PaperEngine:
    def __init__(self, conn: psycopg.Connection, settings: Settings) -> None:
        self.conn = conn
        self.settings = settings

    def apply_signal(self, signal: PaperSignal) -> dict[str, Any] | None:
        pos = repos.get_paper_position(
            self.conn, signal.symbol, self.settings.strategy_cex_paper
        )
        current_side: Side = "flat"
        qty = 0.0
        avg = 0.0
        if pos and float(pos["qty"]) > 0:
            current_side = "long" if pos["side"] == "long" else "flat"
            qty = float(pos["qty"])
            avg = float(pos["avg_price"])

        if signal.target == current_side:
            return None

        if signal.target == "long" and current_side == "flat":
            notional = self.settings.paper_notional_usd
            raw_qty = notional / signal.price if signal.price else 0.0
            fill, fee, slip_usd = apply_fill_costs(
                side="buy",
                price=signal.price,
                qty=raw_qty,
                fee_rate=self.settings.paper_fee_rate,
                slippage_bps=self.settings.paper_slippage_bps,
            )
            qty = (notional - fee) / fill if fill else 0.0
            repos.insert_paper_fill(
                self.conn,
                symbol=signal.symbol,
                side="buy",
                qty=qty,
                price=fill,
                fee_usd=fee,
                slippage_usd=slip_usd,
                strategy=self.settings.strategy_cex_paper,
                strategy_version=self.settings.strategy_version,
            )
            repos.upsert_paper_position(
                self.conn,
                symbol=signal.symbol,
                side="long",
                qty=qty,
                avg_price=fill,
                strategy=self.settings.strategy_cex_paper,
                strategy_version=self.settings.strategy_version,
            )
            return {"action": "buy", "symbol": signal.symbol, "qty": qty, "price": fill}

        if signal.target == "flat" and current_side == "long" and qty > 0:
            fill, fee, slip_usd = apply_fill_costs(
                side="sell",
                price=signal.price,
                qty=qty,
                fee_rate=self.settings.paper_fee_rate,
                slippage_bps=self.settings.paper_slippage_bps,
            )
            repos.insert_paper_fill(
                self.conn,
                symbol=signal.symbol,
                side="sell",
                qty=qty,
                price=fill,
                fee_usd=fee,
                slippage_usd=slip_usd,
                strategy=self.settings.strategy_cex_paper,
                strategy_version=self.settings.strategy_version,
            )
            repos.upsert_paper_position(
                self.conn,
                symbol=signal.symbol,
                side="flat",
                qty=0.0,
                avg_price=avg,
                strategy=self.settings.strategy_cex_paper,
                strategy_version=self.settings.strategy_version,
            )
            return {"action": "sell", "symbol": signal.symbol, "qty": qty, "price": fill}

        return None
