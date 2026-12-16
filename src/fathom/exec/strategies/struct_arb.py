from __future__ import annotations

from datetime import timedelta
from typing import Any

from fathom.strategy.context import StrategyContext
from fathom.strategy.view import View


def basket_side(asks: list[float], bids: list[float], *, cost: float) -> str | None:
    """Buy every YES when the asks sum to less than 1, or sell when the bids sum to more."""
    if asks and sum(asks) < 1.0 - cost:
        return "buy"
    if bids and sum(bids) > 1.0 + cost:
        return "sell"
    return None


def neg_risk_events(payload: list[dict[str, Any]]) -> list[dict[str, Any]]:
    events = []
    for event in payload:
        if not event.get("negRisk"):
            continue
        markets = []
        for market in event.get("markets") or []:
            market_id = market.get("conditionId") or market.get("id")
            if not market_id:
                continue
            markets.append(
                {
                    "market_id": str(market_id),
                    "ask": market.get("bestAsk"),
                    "bid": market.get("bestBid"),
                    "question": market.get("question") or "",
                }
            )
        if len(markets) >= 2:
            events.append(
                {
                    "event_key": str(event.get("id") or event.get("slug") or ""),
                    "markets": markets,
                }
            )
    return events


class PredStructArbStrategy:
    name = "pred_struct_arb"
    version = "v0.1.0"
    lane = "PRED"
    cadence = timedelta(minutes=5)

    def __init__(self, *, cost: float = 0.02) -> None:
        self.cost = cost

    def on_tick(self, ctx: StrategyContext) -> list[View]:
        events = ctx.features.get("neg_risk_events") or []
        out: list[View] = []
        for event in events:
            markets = list(event.get("markets") or [])
            asks = [float(m["ask"]) for m in markets if m.get("ask") is not None]
            bids = [float(m["bid"]) for m in markets if m.get("bid") is not None]
            if len(asks) != len(markets) and len(bids) != len(markets):
                continue
            side = basket_side(asks, bids, cost=self.cost)
            if side is None:
                continue
            for market in markets:
                price = float(market["ask"] if side == "buy" else market["bid"])
                out.append(
                    View(
                        instrument=f"polymarket:{market['market_id']}",
                        kind="target_weight",
                        value=1.0 if side == "buy" else 0.0,
                        event_key=str(event.get("event_key") or ""),
                        meta={
                            "symbol": str(market["market_id"]),
                            "price": price,
                            "side": side,
                            "question": market.get("question") or "",
                            "basket": True,
                        },
                    )
                )
        return out
