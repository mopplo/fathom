from __future__ import annotations

from typing import Any

from fathom.core.config import Settings
from fathom.exec.types import OrderIntent, OrderResult


def _net_fill(
    filled: float, price: float, fees: list[dict[str, Any]], base: str, quote: str
) -> tuple[float, float]:
    """Return (net_base_qty, fee_usd). Base-currency fees reduce qty; quote fees are USD."""
    net, fee_usd = filled, 0.0
    base_u = base.upper()
    quote_u = quote.upper()
    for f in fees:
        cost = float(f.get("cost") or 0)
        cur = str(f.get("currency") or "").upper()
        if cur == base_u:
            net -= cost
            fee_usd += cost * price
        elif cur == quote_u:
            fee_usd += cost
        # Other currencies (e.g. BNB) ignored for fee_usd; kept in raw.
    return net, fee_usd


def _collect_fees(order: dict[str, Any]) -> list[dict[str, Any]]:
    fees = order.get("fees")
    if isinstance(fees, list) and fees:
        return [f for f in fees if isinstance(f, dict)]
    fee = order.get("fee")
    if isinstance(fee, dict):
        return [fee]
    return []


class BinanceLiveAdapter:
    """ccxt Binance spot adapter. Uses sandbox when binance_testnet=True."""

    def __init__(
        self,
        settings: Settings,
        exchange: Any | None = None,
    ) -> None:
        self.settings = settings
        self._exchange = exchange
        self._owns = exchange is None
        self._markets_loaded = False

    def _ex(self) -> Any:
        if self._exchange is not None:
            if not self._markets_loaded and hasattr(self._exchange, "load_markets"):
                self._exchange.load_markets()
                self._markets_loaded = True
            return self._exchange
        try:
            import ccxt  # type: ignore[import-untyped]
        except ImportError as exc:
            raise RuntimeError(
                "ccxt is required for live execution; install with: uv sync --extra live"
            ) from exc
        ex = ccxt.binance(
            {
                "apiKey": self.settings.binance_api_key,
                "secret": self.settings.binance_api_secret,
                "enableRateLimit": True,
                "options": {"defaultType": "spot"},
            }
        )
        if self.settings.binance_testnet:
            ex.set_sandbox_mode(True)
        ex.load_markets()
        self._exchange = ex
        self._markets_loaded = True
        return ex

    def close(self) -> None:
        if self._owns and self._exchange is not None:
            close = getattr(self._exchange, "close", None)
            if callable(close):
                close()
            self._exchange = None

    @staticmethod
    def _market_symbol(symbol_or_market: str) -> str:
        s = symbol_or_market.upper()
        if "/" in s:
            return s
        if s.endswith("USDT"):
            return f"{s[:-4]}/USDT"
        return s

    @staticmethod
    def _base_quote(market: str) -> tuple[str, str]:
        if "/" in market:
            base, quote = market.split("/", 1)
            return base, quote
        return market, "USDT"

    def place(self, intent: OrderIntent) -> OrderResult:
        if not self.settings.binance_api_key or not self.settings.binance_api_secret:
            return OrderResult(status="rejected", reject_reason="missing_binance_keys")
        ex = self._ex()
        market = self._market_symbol(intent.symbol_or_market)
        base, quote = self._base_quote(market)
        qty = float(intent.qty)

        if intent.side == "sell":
            bal = ex.fetch_balance()
            free = bal.get("free") or {}
            available = float(free.get(base) or 0.0)
            qty = min(qty, available)

        try:
            qty = float(ex.amount_to_precision(market, qty))
        except Exception as exc:  # noqa: BLE001
            return OrderResult(status="rejected", reject_reason=f"precision:{exc}")
        if qty <= 0:
            return OrderResult(status="rejected", reject_reason="qty_below_precision")

        try:
            order = ex.create_order(
                market,
                "market",
                intent.side,
                qty,
                None,
                {"clientOrderId": intent.client_order_id[:36]},
            )
        except Exception as exc:  # noqa: BLE001 — surface as reject
            return OrderResult(status="rejected", reject_reason=f"binance:{exc}")

        filled = float(order.get("filled") or order.get("amount") or qty)
        price = float(order.get("average") or order.get("price") or intent.limit_price)
        net_qty, fee_usd = _net_fill(filled, price, _collect_fees(order), base, quote)
        return OrderResult(
            status="filled" if filled > 0 else "submitted",
            price=price,
            qty=net_qty if filled > 0 else float(qty),
            fee_usd=fee_usd,
            slippage_usd=0.0,
            venue_order_id=str(order.get("id") or ""),
            venue_fill_id=str(order.get("id") or ""),
            raw=order if isinstance(order, dict) else {},
        )

    def fetch_open_orders(self, symbol_or_market: str | None = None) -> list[dict[str, Any]]:
        ex = self._ex()
        market = self._market_symbol(symbol_or_market) if symbol_or_market else None
        return list(ex.fetch_open_orders(market))

    def cancel_all(self, symbol_or_market: str | None = None) -> int:
        orders = self.fetch_open_orders(symbol_or_market)
        ex = self._ex()
        n = 0
        for o in orders:
            try:
                ex.cancel_order(o["id"], o.get("symbol"))
                n += 1
            except Exception:  # noqa: BLE001
                continue
        return n

    def fetch_balance_usdt(self) -> float:
        ex = self._ex()
        bal = ex.fetch_balance()
        total = bal.get("total") or {}
        return float(total.get("USDT") or 0.0)
