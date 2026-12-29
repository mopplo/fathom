"""Exercise the live order path on Binance testnet. Never opens the production database."""

from __future__ import annotations

import json
import sys
import time
import uuid
from typing import Any

from fathom.core.config import Settings, get_settings
from fathom.exec.adapters.binance_live import BinanceLiveAdapter
from fathom.exec.market_rules import rules_for
from fathom.exec.quotes import QuoteProvider
from fathom.exec.reconcile import compare_account
from fathom.exec.types import OrderIntent, OrderResult


def refuse_reason(settings: Settings) -> str | None:
    if not settings.binance_testnet:
        return "testnet_required"
    if not settings.binance_api_key or not settings.binance_api_secret:
        return "missing_binance_keys"
    return None


def _intent(
    *,
    side: str,
    qty: float,
    price: float,
    quote: dict[str, Any],
) -> OrderIntent:
    key = uuid.uuid4().hex
    return OrderIntent(
        strategy="crypto_tsmom_daily",
        lane="CRYPTO",
        venue="cex_spot",
        symbol_or_market="BTCUSDT",
        side=side,  # type: ignore[arg-type]
        qty=qty,
        limit_price=price,
        notional_usd=qty * price,
        mode="live",
        client_order_id=key,
        signal_key=key,
        quote_age_s=0.0,
        meta={"quote": quote},
    )


def _quote_meta(quote: Any) -> dict[str, Any]:
    return {
        "captured_ts": quote.captured_at,
        "source": quote.source,
        "best_bid": quote.bids[0][0],
        "best_ask": quote.asks[0][0],
    }


class _Ledger:
    def __init__(self) -> None:
        self.orders: list[dict[str, Any]] = []
        self.fills: list[dict[str, Any]] = []
        self.qty = 0.0
        self._next_id = 1

    def record(self, intent: OrderIntent, result: OrderResult) -> None:
        order_id = self._next_id
        self._next_id += 1
        self.orders.append(
            {
                "id": order_id,
                "status": result.status,
                "strategy": intent.strategy,
                "symbol_or_market": intent.symbol_or_market,
                "side": intent.side,
            }
        )
        if result.status not in {"filled", "partial"} or result.qty <= 0:
            return
        detail = (result.raw or {}).get("venue_detail")
        self.fills.append(
            {
                "order_id": order_id,
                "strategy": intent.strategy,
                "symbol_or_market": intent.symbol_or_market,
                "side": intent.side,
                "qty": result.qty,
                "venue_order_id": result.venue_order_id,
                "venue_detail": detail,
            }
        )
        self.qty += result.qty if intent.side == "buy" else -result.qty


def run_checks(settings: Settings, adapter: Any | None = None) -> dict[str, Any]:
    reason = refuse_reason(settings)
    if reason:
        return {"ok": False, "reason": reason}
    owns = adapter is None
    adapter = adapter or BinanceLiveAdapter(settings)
    detail: dict[str, Any] = {"ok": False, "steps": []}
    ledger = _Ledger()
    placed_ids: list[str] = []

    def place(intent: OrderIntent) -> OrderResult:
        placed_ids.append(intent.client_order_id)
        result = adapter.place(intent)
        ledger.record(intent, result)
        return result

    try:
        quote = QuoteProvider(settings).fetch("CRYPTO", "cex_spot", "BTCUSDT")
        meta = _quote_meta(quote)
        rules = rules_for("BTCUSDT")
        buy_px = float(quote.asks[0][0]) * 1.002
        sell_px = float(quote.bids[0][0]) * 0.998
        # Keep a half sale above the exchange minimum after fees and the sell price.
        target = max(12.0, float(rules.min_notional) * 3)
        qty = rules.floor_qty(max(target / buy_px, float(rules.min_qty)))
        baseline = adapter.fetch_balances()
        started_ms = int((time.time() - 5) * 1000)

        bought = place(_intent(side="buy", qty=qty, price=buy_px, quote=meta))
        detail["steps"].append({"buy": bought.status, "qty": bought.qty})
        if bought.status not in {"filled", "partial"} or bought.qty <= 0:
            detail["reason"] = bought.reject_reason or bought.status
            return detail

        half = rules.floor_qty(bought.qty / 2)
        partial = place(_intent(side="sell", qty=half, price=sell_px, quote=meta))
        detail["steps"].append({"partial_sell": partial.status, "qty": partial.qty})
        rest = rules.floor_qty(max(0.0, bought.qty - partial.qty))
        closed = place(_intent(side="sell", qty=rest, price=sell_px, quote=meta))
        detail["steps"].append({"full_sell": closed.status, "qty": closed.qty})
        again = place(_intent(side="buy", qty=qty, price=buy_px, quote=meta))
        detail["steps"].append({"rebuy": again.status, "qty": again.qty})
        if again.status in {"filled", "partial"} and again.qty > 0:
            flatten = rules.floor_qty(again.qty)
            place(_intent(side="sell", qty=flatten, price=sell_px, quote=meta))

        tiny = place(_intent(side="buy", qty=float(rules.min_qty), price=buy_px, quote=meta))
        detail["steps"].append({"below_minimum": tiny.reject_reason or tiny.status})

        lost = _intent(side="buy", qty=qty, price=buy_px, quote=meta)
        placed_ids.append(lost.client_order_id)
        adapter.place(lost)  # Discard the response; recover only by client order id.
        recovered = adapter.query_order(
            "BTCUSDT",
            lost.client_order_id,
            side="buy",
            qty=qty,
            limit_price=buy_px,
        )
        ledger.record(lost, recovered)
        duplicate = placed_ids.count(lost.client_order_id) != 1
        detail["steps"].append(
            {
                "lost_response": "discarded",
                "recovered": recovered.status,
                "same_order": bool(recovered.venue_order_id) and not duplicate,
                "duplicate_place": duplicate,
            }
        )
        if recovered.status in {"filled", "partial"} and recovered.qty > 0:
            place(
                _intent(
                    side="sell",
                    qty=rules.floor_qty(recovered.qty),
                    price=sell_px,
                    quote=meta,
                )
            )

        balances = adapter.fetch_balances()
        trades = adapter.fetch_trades("BTCUSDT", started_ms)
        issues = compare_account(
            baseline=baseline,
            balances=balances,
            orders=ledger.orders,
            fills=ledger.fills,
            positions=[
                {
                    "strategy": "crypto_tsmom_daily",
                    "symbol_or_market": "BTCUSDT",
                    "qty": ledger.qty,
                }
            ],
            trades={"BTCUSDT": trades},
        )
        detail["reconcile_issues"] = issues
        detail["ok"] = (
            bought.status in {"filled", "partial"}
            and partial.status in {"filled", "partial"}
            and closed.status in {"filled", "partial", "rejected"}
            and again.status in {"filled", "partial"}
            and (tiny.reject_reason == "below_min_notional" or tiny.status == "rejected")
            and recovered.status in {"filled", "partial"}
            and bool(recovered.venue_order_id)
            and not duplicate
            and not issues
        )
        return detail
    finally:
        if owns:
            adapter.close()


def main() -> None:
    settings = get_settings()
    result = run_checks(settings)
    print(json.dumps(result, indent=2, default=str))
    sys.exit(0 if result.get("ok") else 1)


if __name__ == "__main__":
    main()
