from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from decimal import ROUND_FLOOR, Decimal
from typing import Any

import httpx

logger = logging.getLogger("fathom.exec.market_rules")

_LOCK = threading.Lock()
_CACHE: dict[str, MarketRules] = {}


class MarketRulesError(RuntimeError):
    """Exchange filters could not be loaded. Callers must not trade."""


@dataclass(frozen=True)
class MarketRules:
    step: Decimal
    min_qty: Decimal
    min_notional: Decimal

    def floor_qty(self, qty: float) -> float:
        if qty <= 0 or self.step <= 0:
            return 0.0
        steps = (Decimal(str(qty)) / self.step).to_integral_value(rounding=ROUND_FLOOR)
        stepped = steps * self.step
        return float(stepped)

    def tradable(self, qty: float, price: float) -> bool:
        floored = self.floor_qty(qty)
        if floored <= 0 or price <= 0:
            return False
        if Decimal(str(floored)) + Decimal("0") < self.min_qty:
            return False
        return Decimal(str(floored)) * Decimal(str(price)) + Decimal("1e-12") >= self.min_notional


def parse_exchange_filters(filters: list[dict[str, Any]]) -> MarketRules:
    step = min_qty = min_notional = None
    for item in filters:
        kind = item.get("filterType")
        if kind == "LOT_SIZE":
            step = Decimal(str(item["stepSize"]))
            min_qty = Decimal(str(item["minQty"]))
        elif kind in {"NOTIONAL", "MIN_NOTIONAL"} and min_notional is None:
            raw = item.get("minNotional", item.get("notional"))
            if raw is not None:
                min_notional = Decimal(str(raw))
    if step is None or min_qty is None or min_notional is None or step <= 0:
        raise MarketRulesError("exchange filters are incomplete")
    return MarketRules(step=step, min_qty=min_qty, min_notional=min_notional)


def rules_for(symbol: str, *, client: httpx.Client | None = None) -> MarketRules:
    key = symbol.upper()
    with _LOCK:
        cached = _CACHE.get(key)
    if cached is not None:
        return cached
    owns = client is None
    http = client or httpx.Client(timeout=15.0)
    try:
        resp = http.get(
            "https://api.binance.com/api/v3/exchangeInfo",
            params={"symbol": key},
        )
        resp.raise_for_status()
        symbols = resp.json().get("symbols") or []
        if not symbols:
            raise MarketRulesError(f"no exchange info for {key}")
        rules = parse_exchange_filters(list(symbols[0].get("filters") or []))
    except MarketRulesError:
        raise
    except Exception as exc:
        raise MarketRulesError(f"exchange rules unavailable for {key}") from exc
    finally:
        if owns:
            http.close()
    with _LOCK:
        _CACHE[key] = rules
    return rules


def clear_rules_cache() -> None:
    with _LOCK:
        _CACHE.clear()
