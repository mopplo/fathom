from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Any

from fathom.adapters.cex_spot import CexSpotAdapter
from fathom.core.config import Settings
from fathom.exec.market_rules import rules_for
from fathom.exec.types import Signal
from fathom.strategy.clock import SystemClock
from fathom.strategy.context import StrategyContext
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
    """Positive when the close is above the close `lookback` bars earlier."""
    if lookback <= 0 or len(closes) < lookback + 1:
        return None
    if closes[-lookback - 1] <= 0:
        return None
    ret = closes[-1] / closes[-lookback - 1] - 1.0
    return 1.0 if ret > 0 else 0.0


def normalize_components(
    components: dict[str, Any] | None,
    held: float,
    lookbacks: tuple[int, ...],
) -> dict[str, float]:
    """Match stored component quantities to the actual position."""
    keys = [str(lb) for lb in lookbacks]
    if held <= 1e-12:
        return {k: 0.0 for k in keys}
    values = {k: max(0.0, float((components or {}).get(k) or 0.0)) for k in keys}
    total = sum(values.values())
    if total <= 1e-15:
        return {k: held / len(keys) for k in keys}
    return {k: v * held / total for k, v in values.items()}


def blend_components(
    before: dict[str, float],
    target: dict[str, float],
    actual: float,
    *,
    rules: Any = None,
    price: float = 0.0,
) -> dict[str, float]:
    """Component state after a fill. An order short by dust or at most 1% counts as done."""
    if actual <= 1e-12:
        return {k: 0.0 for k in target}
    start = sum(before.values())
    end = sum(target.values())
    order = abs(end - start)
    gap = abs(actual - end)
    filled = order <= 1e-15 or gap <= max(1e-12, order * 0.01)
    if not filled and rules is not None and price > 0:
        filled = not rules.tradable(gap, price)
    if filled:
        # Exited components go to zero; the coins left belong to components still held.
        live = {k: v for k, v in target.items() if v > 1e-12}
        live_total = sum(live.values())
        if live_total <= 1e-15:
            return {k: 0.0 for k in target}
        return {k: actual * live.get(k, 0.0) / live_total for k in target}
    fraction = min(1.0, max(0.0, (actual - start) / (end - start)))
    values = {
        k: before.get(k, 0.0) + fraction * (target[k] - before.get(k, 0.0)) for k in target
    }
    total = sum(values.values())
    if total <= 1e-15:
        return {k: actual / len(target) for k in target}
    return {k: max(0.0, v) * actual / total for k, v in values.items()}


class CryptoTsmomStrategy:
    """Long-only daily time-series momentum. Each lookback owns an equal sleeve."""

    name = "crypto_tsmom_daily"
    version = "v0.2.0"
    lane = "CRYPTO"
    cadence = timedelta(days=1)

    def __init__(
        self,
        symbols: list[str],
        *,
        lookback: int = 20,
        vol_window: int = 20,
        lookbacks: list[int] | tuple[int, ...] | None = None,
        vol_target: float = 0.01,
    ) -> None:
        self.symbols = symbols
        self.lookbacks = tuple(int(x) for x in (lookbacks or [lookback]))
        self.lookback = max(self.lookbacks)
        self.vol_window = vol_window
        self.vol_target = vol_target

    @classmethod
    def from_params(cls, symbols: list[str], params: dict[str, Any]) -> CryptoTsmomStrategy:
        lookbacks = [int(x) for x in (params.get("lookbacks") or [params.get("lookback") or 20])]
        return cls(
            symbols,
            lookbacks=lookbacks,
            vol_window=int(params.get("vol_window") or 20),
            vol_target=float(params.get("vol_target") or 0.01),
        )

    def decide(
        self,
        closes: list[float],
        components: dict[str, float],
        sleeve_usd: float,
    ) -> dict[str, float] | None:
        """Target quantity per component. Only direction changes cause trades."""
        directions = {str(lb): momentum_direction(closes, lb) for lb in self.lookbacks}
        if any(d is None for d in directions.values()):
            return None
        vol = realized_vol(closes, self.vol_window)
        if vol is None:
            return None
        price = closes[-1]
        scale = min(1.0, self.vol_target / vol) if vol > 0 and self.vol_target > 0 else 1.0
        out: dict[str, float] = {}
        for key, direction in directions.items():
            held = float(components.get(key) or 0.0)
            if direction and direction > 0:
                if held > 1e-12:
                    out[key] = held
                else:
                    notional = sleeve_usd / len(self.lookbacks) * scale
                    out[key] = notional / price if price > 0 else 0.0
            else:
                out[key] = 0.0
        return out

    def on_tick(self, ctx: StrategyContext) -> list[View]:
        out: list[View] = []
        limit = max(self.lookback, self.vol_window) + 5
        for symbol in self.symbols:
            closes = ctx.data.closes(symbol, "1d", limit, ctx.now)
            directions = [momentum_direction(closes, lb) for lb in self.lookbacks]
            if any(d is None for d in directions):
                continue
            direction = sum(float(d or 0.0) for d in directions) / len(directions)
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
                        "vol_target": self.vol_target,
                        "bar_count": len(closes),
                        "target": "long" if direction > 0 else "flat",
                    },
                )
            )
        return out

    def signal(
        self,
        symbol: str,
        closes: list[float],
        position: dict[str, Any] | None,
        *,
        sleeve_usd: float,
        now: datetime,
        strategy_version: str = "",
        rules: Any = None,
    ) -> Signal | None:
        pos = position or {}
        held = float(pos.get("qty") or 0.0)
        price = float(closes[-1]) if closes else 0.0
        # Unsellable dust stays on the ledger for reconciliation, but it is not a position.
        decision_qty = held
        if rules is not None and held > 0 and price > 0 and not rules.tradable(held, price):
            decision_qty = 0.0
        before = normalize_components(pos.get("trend_components"), decision_qty, self.lookbacks)
        target = self.decide(closes, before, sleeve_usd)
        if target is None:
            return None
        target_qty = sum(target.values())
        delta = target_qty - decision_qty
        if abs(delta) <= max(1e-12, decision_qty * 1e-9):
            return None
        side = "buy" if delta > 0 else "sell"
        qty = abs(delta)
        if side == "sell" and target_qty <= 1e-12:
            qty = held
        if rules is not None:
            send_qty = rules.floor_qty(qty if side == "buy" else min(qty, held))
            if not rules.tradable(send_qty, price):
                return None
            if side == "buy":
                qty = send_qty
            elif target_qty > 1e-12:
                qty = send_qty
        day = now.astimezone(UTC).date().isoformat()
        return Signal(
            strategy=self.name,
            lane="CRYPTO",
            venue="cex_spot",
            symbol_or_market=symbol,
            target="long" if target_qty > 1e-12 else "flat",
            side=side,  # type: ignore[arg-type]
            price=price,
            qty=qty,
            notional_usd=qty * price,
            signal_key=f"{self.name}:{symbol}:{side}:{day}:{strategy_version}",
            quote_age_s=0.0,
            meta={
                "bar_count": len(closes),
                "event_key": symbol,
                "strategy_version": strategy_version,
                "trend_before": before,
                "trend_target": target,
            },
        )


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
        strategy = CryptoTsmomStrategy.from_params(
            list(settings.paper_symbol_list), spec.params if spec else {}
        )
        now = SystemClock().now()
        data = LiveMarketData(cex=ad)
        sleeve = spec.sleeve_usd if spec and spec.sleeve_usd > 0 else settings.paper_notional_usd
        version = version_for(strategy.name)
        out: list[Signal] = []
        limit = max(strategy.lookback, strategy.vol_window) + 5
        for symbol in strategy.symbols:
            rules = rules_for(symbol)
            if owns:
                rows = ad.get_klines(symbol, interval="1d", limit=limit + 1)
                closed = [
                    (datetime.fromtimestamp(int(r[6]) / 1000, UTC), float(r[4]))
                    for r in rows
                    if len(r) >= 7 and datetime.fromtimestamp(int(r[6]) / 1000, UTC) <= now
                ]
                closed.sort()
                if not closed or now - closed[-1][0] > timedelta(days=1, hours=1):
                    raise RuntimeError(f"daily candles unavailable or stale for {symbol}")
                closes = [c for _, c in closed[-limit:]]
            else:
                closes = data.closes(symbol, "1d", limit, now)
            sig = strategy.signal(
                symbol,
                closes,
                (positions or {}).get(symbol),
                sleeve_usd=sleeve,
                now=now,
                strategy_version=version,
                rules=rules,
            )
            if sig is not None:
                out.append(sig)
        return out
    finally:
        if owns:
            ad.close()
