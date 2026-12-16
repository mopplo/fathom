from __future__ import annotations

from typing import Any, Literal

from fathom.adapters.cex_spot import CexSpotAdapter
from fathom.core.config import Settings
from fathom.exec.types import Signal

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


def collect_cex_ma_signals(
    *,
    settings: Settings,
    adapter: CexSpotAdapter | None = None,
    positions: dict[str, dict[str, Any]] | None = None,
) -> list[Signal]:
    owns = adapter is None
    ad = adapter or CexSpotAdapter(settings)
    positions = positions or {}
    out: list[Signal] = []
    try:
        for symbol in settings.paper_symbol_list:
            klines = ad.get_klines(
                symbol, interval="1h", limit=max(settings.paper_ma_slow + 5, 60)
            )
            closes = [float(row[4]) for row in klines]
            crossed = ma_crossover_target(
                closes, fast=settings.paper_ma_fast, slow=settings.paper_ma_slow
            )
            if crossed is None:
                continue
            target, price = crossed
            pos = positions.get(symbol) or {}
            qty_open = float(pos.get("qty") or 0)
            current: Side = "long" if qty_open > 0 else "flat"
            if target == current:
                continue
            if target == "long":
                notional = settings.paper_notional_usd
                qty = notional / price if price else 0.0
                out.append(
                    Signal(
                        strategy="cex_ma_paper",
                        lane="CRYPTO",
                        venue="cex_spot",
                        symbol_or_market=symbol,
                        target="long",
                        side="buy",
                        price=price,
                        qty=qty,
                        notional_usd=notional,
                        signal_key=f"cex_ma:{symbol}:long:{len(closes)}:{price:.4f}",
                        quote_age_s=0.0,
                        meta={"bar_count": len(closes)},
                    )
                )
            else:
                if qty_open <= 0:
                    continue
                out.append(
                    Signal(
                        strategy="cex_ma_paper",
                        lane="CRYPTO",
                        venue="cex_spot",
                        symbol_or_market=symbol,
                        target="flat",
                        side="sell",
                        price=price,
                        qty=qty_open,
                        notional_usd=qty_open * price,
                        signal_key=f"cex_ma:{symbol}:flat:{len(closes)}:{price:.4f}",
                        quote_age_s=0.0,
                        meta={"bar_count": len(closes)},
                    )
                )
    finally:
        if owns:
            ad.close()
    return out
