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
from fathom.exec.types import OrderIntent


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


def run_checks(settings: Settings, adapter: BinanceLiveAdapter | None = None) -> dict[str, Any]:
    reason = refuse_reason(settings)
    if reason:
        return {"ok": False, "reason": reason}
    owns = adapter is None
    adapter = adapter or BinanceLiveAdapter(settings)
    detail: dict[str, Any] = {"ok": False, "steps": []}
    try:
        quote = QuoteProvider(settings).fetch("CRYPTO", "cex_spot", "BTCUSDT")
        meta = _quote_meta(quote)
        rules = rules_for("BTCUSDT")
        buy_px = float(quote.asks[0][0]) * 1.002
        sell_px = float(quote.bids[0][0]) * 0.998
        qty = rules.floor_qty(max(12.0 / buy_px, float(rules.min_qty)))
        baseline = adapter.fetch_balances()

        bought = adapter.place(_intent(side="buy", qty=qty, price=buy_px, quote=meta))
        detail["steps"].append({"buy": bought.status, "qty": bought.qty})
        if bought.status not in {"filled", "partial"} or bought.qty <= 0:
            detail["reason"] = bought.reject_reason or bought.status
            return detail

        half = rules.floor_qty(bought.qty / 2)
        partial = adapter.place(_intent(side="sell", qty=half, price=sell_px, quote=meta))
        detail["steps"].append({"partial_sell": partial.status, "qty": partial.qty})
        rest = rules.floor_qty(max(0.0, bought.qty - partial.qty))
        closed = adapter.place(_intent(side="sell", qty=rest, price=sell_px, quote=meta))
        detail["steps"].append({"full_sell": closed.status, "qty": closed.qty})
        again = adapter.place(_intent(side="buy", qty=qty, price=buy_px, quote=meta))
        detail["steps"].append({"rebuy": again.status, "qty": again.qty})
        if again.status in {"filled", "partial"} and again.qty > 0:
            flatten = rules.floor_qty(again.qty)
            adapter.place(_intent(side="sell", qty=flatten, price=sell_px, quote=meta))

        tiny = adapter.place(
            _intent(side="buy", qty=float(rules.min_qty), price=buy_px, quote=meta)
        )
        detail["steps"].append({"below_minimum": tiny.reject_reason or tiny.status})

        lost = _intent(side="buy", qty=qty, price=buy_px, quote=meta)
        placed = adapter.place(lost)
        recovered = adapter.query_order(
            "BTCUSDT",
            lost.client_order_id,
            side="buy",
            qty=qty,
            limit_price=buy_px,
        )
        detail["steps"].append(
            {
                "lost_response": placed.status,
                "recovered": recovered.status,
                "same_order": placed.venue_order_id == recovered.venue_order_id,
            }
        )
        if recovered.status in {"filled", "partial"} and recovered.qty > 0:
            adapter.place(
                _intent(
                    side="sell",
                    qty=rules.floor_qty(recovered.qty),
                    price=sell_px,
                    quote=meta,
                )
            )

        balances = adapter.fetch_balances()
        trades = adapter.fetch_trades("BTCUSDT", int((time.time() - 3600) * 1000))
        detail["reconcile_inputs"] = {
            "baseline_assets": sorted(baseline),
            "balance_assets": sorted(balances),
            "trades": len(trades),
        }
        # A dedicated testnet account starts from the balances captured above.
        issues = compare_account(
            baseline=baseline,
            balances=balances,
            orders=[],
            fills=[],
            positions=[],
            trades={"BTCUSDT": []},
        )
        detail["balance_changed"] = bool(issues)
        detail["ok"] = (
            bought.status in {"filled", "partial"}
            and partial.status in {"filled", "partial"}
            and closed.status in {"filled", "partial", "rejected"}
            and again.status in {"filled", "partial"}
            and (tiny.reject_reason == "below_min_notional" or tiny.status == "rejected")
            and recovered.status in {"filled", "partial", "rejected"}
            and placed.venue_order_id == recovered.venue_order_id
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
