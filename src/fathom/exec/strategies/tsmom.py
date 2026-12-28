from __future__ import annotations

import math
from datetime import timedelta
from typing import Any

from fathom.adapters.cex_spot import CexSpotAdapter
from fathom.core.config import Settings
from fathom.exec.strategies.cex_ma import _views_to_signals
from fathom.exec.types import Signal
from fathom.strategy.clock import SystemClock
from fathom.strategy.context import EmptyFeatures, StrategyContext
from fathom.strategy.marketdata import LiveMarketData
from fathom.strategy.registry import find_spec, version_for
from fathom.strategy.view import View


def realized_vol(closes: list[float], window: int) -> float | None:
    if window < 2 or len(closes) < window + 1:
        return None
    rets = []
    tail = closes[-(window + 1) :]
    for prev, cur in zip(tail, tail[1:], strict=False):
        if prev <= 0:
            return None
        rets.append(cur / prev - 1.0)
    if len(rets) < 2:
        return None
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
    return math.sqrt(var)


def momentum_direction(closes: list[float], lookback: int) -> float | None:
    if lookback <= 0 or len(closes) < lookback + 1:
        return None
    if closes[-lookback] <= 0:
        return None
    ret = closes[-1] / closes[-lookback] - 1.0
    return 1.0 if ret > 0 else 0.0


class CryptoTsmomStrategy:
    """Long-only daily time-series momentum. Volatility scaling happens in the sizer."""

    name = "crypto_tsmom_daily"
    version = "v0.1.0"
    lane = "CRYPTO"
    cadence = timedelta(days=1)

    def __init__(self, symbols: list[str], *, lookback: int = 20, vol_window: int = 20) -> None:
        self.symbols = symbols
        self.lookback = lookback
        self.vol_window = vol_window

    def on_tick(self, ctx: StrategyContext) -> list[View]:
        out: list[View] = []
        limit = max(self.lookback, self.vol_window) + 5
        for symbol in self.symbols:
            closes = ctx.data.closes(symbol, "1d", limit, ctx.now)
            direction = momentum_direction(closes, self.lookback)
            if direction is None:
                continue
            vol = realized_vol(closes, self.vol_window)
            out.append(
                View(
                    instrument=f"binance:{symbol}",
                    kind="target_weight",
                    value=direction,
                    event_key=symbol,
                    meta={
                        "symbol": symbol,
                        "price": closes[-1],
                        "volatility": vol,
                        "vol_target": 0.02,
                        "bar_count": len(closes),
                        "target": "long" if direction > 0 else "flat",
                    },
                )
            )
        return out


def collect_tsmom_signals(
    *,
    settings: Settings,
    adapter: CexSpotAdapter | None = None,
    positions: dict[str, dict[str, Any]] | None = None,
) -> list[Signal]:
    owns = adapter is None
    ad = adapter or CexSpotAdapter(settings)
    try:
        spec = find_spec("crypto_tsmom_daily")
        params = spec.params if spec else {}
        lookback = int(params.get("lookback") or 20)
        strategy = CryptoTsmomStrategy(
            list(settings.paper_symbol_list),
            lookback=lookback,
            vol_window=int(params.get("vol_window") or lookback),
        )
        ctx = StrategyContext(
            now=SystemClock().now(),
            data=LiveMarketData(cex=ad),
            positions={},
            features=EmptyFeatures(),
        )
        views = strategy.on_tick(ctx)
        for view in views:
            view.meta["strategy_version"] = version_for(strategy.name)
        sleeve = spec.sleeve_usd if spec and spec.sleeve_usd > 0 else settings.paper_notional_usd
        return _views_to_signals(
            views,
            positions or {},
            sleeve_usd=sleeve,
            strategy=strategy.name,
            key_prefix=strategy.name,
        )
    finally:
        if owns:
            ad.close()
