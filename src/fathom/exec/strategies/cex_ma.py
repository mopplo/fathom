from __future__ import annotations

from datetime import timedelta
from typing import Any, Literal

from fathom.adapters.cex_spot import CexSpotAdapter
from fathom.core.config import Settings
from fathom.exec.types import Signal
from fathom.portfolio.sizer import size_target_weight
from fathom.strategy.clock import SystemClock
from fathom.strategy.context import EmptyFeatures, StrategyContext
from fathom.strategy.marketdata import LiveMarketData
from fathom.strategy.registry import version_for
from fathom.strategy.view import View

Side = Literal["flat", "long"]


def sma(values: list[float], window: int) -> float | None:
    if window <= 0 or len(values) < window:
        return None
    chunk = values[-window:]
    return sum(chunk) / window


def ma_crossover_target(
    closes: list[float],
    *,
    fast: int,
    slow: int,
) -> tuple[Side, float] | None:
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
        return "long", price
    if was_above and now_below:
        return "flat", price
    return None


class CexMaStrategy:
    """Moving-average crossover. Reads only closed bars from the data view."""

    name = "cex_ma_paper"
    version = "v0.1.0"
    lane = "CRYPTO"
    cadence = timedelta(hours=1)

    def __init__(
        self,
        symbols: list[str],
        *,
        fast: int,
        slow: int,
        interval: str = "1h",
    ) -> None:
        self.symbols = symbols
        self.fast = fast
        self.slow = slow
        self.interval = interval

    def on_tick(self, ctx: StrategyContext) -> list[View]:
        limit = max(self.slow + 5, 60)
        out: list[View] = []
        for symbol in self.symbols:
            closes = ctx.data.closes(symbol, self.interval, limit, ctx.now)
            crossed = ma_crossover_target(closes, fast=self.fast, slow=self.slow)
            if crossed is None:
                continue
            target, price = crossed
            out.append(
                View(
                    instrument=f"binance:{symbol}",
                    kind="target_weight",
                    value=1.0 if target == "long" else 0.0,
                    confidence=1.0,
                    event_key=symbol,
                    meta={
                        "symbol": symbol,
                        "price": price,
                        "bar_count": len(closes),
                        "target": target,
                        "strategy_version": version_for(self.name),
                    },
                )
            )
        return out


def _views_to_signals(
    views: list[View],
    positions: dict[str, dict[str, Any]],
    *,
    sleeve_usd: float,
    strategy: str = "cex_ma_paper",
    key_prefix: str = "cex_ma",
) -> list[Signal]:
    out: list[Signal] = []
    for view in views:
        if view.kind != "target_weight":
            continue
        symbol = str(view.meta["symbol"])
        price = float(view.meta["price"])
        bar_count = int(view.meta["bar_count"])
        target: Side = "long" if view.value > 0 else "flat"
        pos = positions.get(symbol) or {}
        qty_open = float(pos.get("qty") or 0)
        current: Side = "long" if qty_open > 0 else "flat"
        if target == current:
            continue
        sized = size_target_weight(
            view,
            price=price,
            volatility=view.meta.get("volatility"),
            sleeve_usd=sleeve_usd,
            vol_target=float(view.meta.get("vol_target") or 0.0),
        )
        notional = sized.notional_usd
        if target == "long":
            qty = sized.qty
            out.append(
                Signal(
                    strategy=strategy,
                    lane="CRYPTO",
                    venue="cex_spot",
                    symbol_or_market=symbol,
                    target="long",
                    side="buy",
                    price=price,
                    qty=qty,
                    notional_usd=notional,
                    signal_key=f"{key_prefix}:{symbol}:long:{bar_count}:{price:.4f}",
                    quote_age_s=0.0,
                    meta={
                        "bar_count": bar_count,
                        "event_key": view.event_key,
                        "strategy_version": view.meta.get("strategy_version", ""),
                    },
                )
            )
        elif qty_open > 0:
            out.append(
                Signal(
                    strategy=strategy,
                    lane="CRYPTO",
                    venue="cex_spot",
                    symbol_or_market=symbol,
                    target="flat",
                    side="sell",
                    price=price,
                    qty=qty_open,
                    notional_usd=qty_open * price,
                    signal_key=f"{key_prefix}:{symbol}:flat:{bar_count}:{price:.4f}",
                    quote_age_s=0.0,
                    meta={
                        "bar_count": bar_count,
                        "event_key": view.event_key,
                        "strategy_version": view.meta.get("strategy_version", ""),
                    },
                )
            )
    return out


def collect_cex_ma_signals(
    *,
    settings: Settings,
    adapter: CexSpotAdapter | None = None,
    positions: dict[str, dict[str, Any]] | None = None,
) -> list[Signal]:
    owns = adapter is None
    ad = adapter or CexSpotAdapter(settings)
    positions = positions or {}
    try:
        strategy = CexMaStrategy(
            list(settings.paper_symbol_list),
            fast=settings.paper_ma_fast,
            slow=settings.paper_ma_slow,
        )
        ctx = StrategyContext(
            now=SystemClock().now(),
            data=LiveMarketData(cex=ad),
            positions={},
            features=EmptyFeatures(),
        )
        views = strategy.on_tick(ctx)
        emitted = {str(v.meta.get("symbol")) for v in views}
        # Retry an exit if the original death cross was missed or its sell was rejected.
        for symbol, pos in positions.items():
            if symbol not in settings.paper_symbol_list or symbol in emitted:
                continue
            if float(pos.get("qty") or 0) <= 0:
                continue
            closes = ctx.data.closes(symbol, strategy.interval, strategy.slow + 1, ctx.now)
            if len(closes) < strategy.slow + 1:
                continue
            fast = sma(closes[-strategy.fast :], strategy.fast)
            slow = sma(closes[-strategy.slow :], strategy.slow)
            if fast < slow:
                views.append(
                    View(
                        instrument=f"binance:{symbol}",
                        kind="target_weight",
                        value=0.0,
                        confidence=1.0,
                        event_key=symbol,
                        meta={
                            "symbol": symbol,
                            "price": closes[-1],
                            "bar_count": len(closes),
                            "target": "flat",
                            "strategy_version": version_for(strategy.name),
                            "exit_retry": True,
                        },
                    )
                )
        # Retired from new entries: only close positions this strategy already holds.
        return [
            s
            for s in _views_to_signals(views, positions, sleeve_usd=settings.paper_notional_usd)
            if s.side == "sell"
        ]
    finally:
        if owns:
            ad.close()

