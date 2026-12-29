from __future__ import annotations

from dataclasses import replace

from fathom.core.config import Settings
from fathom.core.fees import polymarket_fee
from fathom.exec.fill_sim import BookLevel, simulate_fill
from fathom.exec.quotes import Quote, QuoteError, check_fresh
from fathom.exec.types import OrderIntent, OrderResult


def _levels(raw: object) -> list[BookLevel]:
    out: list[BookLevel] = []
    if not isinstance(raw, list):
        return out
    for row in raw:
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            continue
        out.append(BookLevel(price=float(row[0]), qty=float(row[1])))
    return out


class PaperAdapter:
    """Simulate fills against a current order book. Never fall back to the signal price."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def place(self, intent: OrderIntent) -> OrderResult:
        book = intent.meta.get("book") if isinstance(intent.meta.get("book"), dict) else {}
        quote = intent.meta.get("quote")
        bids = _levels(book.get("bids"))
        asks = _levels(book.get("asks"))
        side_levels = asks if intent.side == "buy" else bids
        if not isinstance(quote, dict) or not side_levels:
            return OrderResult(status="rejected", reject_reason="quote_unavailable")
        try:
            age = check_fresh(
                Quote(
                    bids=[],
                    asks=[],
                    captured_at=float(quote["captured_ts"]),
                    source=str(quote.get("source") or ""),
                )
            )
        except (QuoteError, KeyError, TypeError, ValueError) as exc:
            reason = exc.reason if isinstance(exc, QuoteError) else "quote_unavailable"
            return OrderResult(status="rejected", reject_reason=reason)

        pred = intent.lane == "PRED"
        if pred and intent.meta.get("polymarket_fee_rate") is None:
            return OrderResult(status="rejected", reject_reason="fee_unavailable")
        fee_rate = (
            float(intent.meta["polymarket_fee_rate"]) if pred else self.settings.paper_fee_rate
        )

        qty = intent.qty
        intent_qty = intent.qty
        rules = None
        if not pred:
            from fathom.exec.market_rules import MarketRulesError, rules_for

            try:
                rules = rules_for(intent.symbol_or_market)
            except MarketRulesError:
                return OrderResult(status="rejected", reject_reason="rules_unavailable")
            qty = rules.floor_qty(qty)
            if qty <= 0:
                return OrderResult(status="rejected", reject_reason="qty_below_precision")
            intent_qty = qty
        if intent.side == "buy":
            # Keep the dollar cost within the requested notional when walking deeper levels.
            remaining = qty
            budget = float(intent.notional_usd)
            allowed = 0.0
            for lv in sorted(asks, key=lambda x: x.price):
                if lv.price > intent.limit_price + 1e-12 or remaining <= 1e-12:
                    break
                take = min(remaining, lv.qty, budget / lv.price)
                if take <= 0:
                    break
                allowed += take
                budget -= take * lv.price
                remaining -= take
            if allowed > 0:
                qty = allowed

        sim = simulate_fill(
            side=intent.side,
            qty=qty,
            limit_price=intent.limit_price,
            fee_rate=0.0 if pred else fee_rate,
            slippage_bps=self.settings.paper_slippage_bps,
            bids=bids,
            asks=asks,
        )
        snapshot = dict(sim.quote_snapshot or {})
        snapshot["bids"] = (snapshot.get("bids") or [])[:10]
        snapshot["asks"] = (snapshot.get("asks") or [])[:10]
        snapshot["quote"] = {**quote, "age_s": age}
        snapshot["signal_price"] = intent.meta.get("signal_price")

        if sim.status == "rejected":
            return OrderResult(
                status="rejected",
                reject_reason=sim.reject_reason,
                fill_model=sim.fill_model,
                raw={"quote_snapshot": snapshot},
            )

        filled_qty = sim.qty
        fee = sim.fee_usd
        if rules is not None:
            filled_qty = rules.floor_qty(sim.qty)
            if not rules.tradable(filled_qty, sim.price):
                return OrderResult(
                    status="rejected",
                    reject_reason="below_min_notional",
                    fill_model=sim.fill_model,
                    raw={"quote_snapshot": snapshot},
                )
            fee = sim.price * filled_qty * fee_rate
            if intent.side == "buy":
                # Match Binance spot: the buy fee is taken from the coin received.
                filled_qty = filled_qty * (1.0 - fee_rate)
        if pred:
            fee = 0.0
            remaining = sim.qty
            for lv in sorted(side_levels, key=lambda x: x.price, reverse=intent.side == "sell"):
                take = min(remaining, lv.qty)
                fee += polymarket_fee(take, lv.price, fee_rate)
                remaining -= take
                if remaining <= 1e-12:
                    break
            snapshot["polymarket_fee_rate"] = fee_rate

        best = float(quote["best_ask"] if intent.side == "buy" else quote["best_bid"])
        mid = (float(quote["best_ask"]) + float(quote["best_bid"])) / 2.0
        status = sim.status
        if intent.side == "buy" and sim.qty < intent_qty - max(1e-12, intent_qty * 1e-9):
            spent = sim.price * sim.qty
            if spent < intent.notional_usd * (1 - 1e-6):
                status = "partial"
        sim = replace(sim, qty=filled_qty, slippage_usd=abs(sim.price - mid) * filled_qty)
        snapshot["best_price"] = best
        return OrderResult(
            status=status,
            price=sim.price,
            qty=sim.qty,
            fee_usd=fee,
            slippage_usd=sim.slippage_usd,
            venue_order_id=f"paper:{intent.client_order_id[:16]}",
            venue_fill_id=f"paper-fill:{intent.client_order_id[:16]}",
            fill_model=sim.fill_model,
            raw={"quote_snapshot": snapshot},
        )
