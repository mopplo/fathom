from __future__ import annotations

from typing import Any

from fathom.core.config import Settings
from fathom.exec.types import OrderIntent, OrderResult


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

    def _ex(self) -> Any:
        if self._exchange is not None:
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
        self._exchange = ex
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

    def place(self, intent: OrderIntent) -> OrderResult:
        if not self.settings.binance_api_key or not self.settings.binance_api_secret:
            return OrderResult(status="rejected", reject_reason="missing_binance_keys")
        ex = self._ex()
        market = self._market_symbol(intent.symbol_or_market)
        try:
            order = ex.create_order(
                market,
                "market",
                intent.side,
                intent.qty,
                None,
                {"clientOrderId": intent.client_order_id[:36]},
            )
        except Exception as exc:  # noqa: BLE001 — surface as reject
            return OrderResult(status="rejected", reject_reason=f"binance:{exc}")

        filled = float(order.get("filled") or order.get("amount") or intent.qty)
        price = float(order.get("average") or order.get("price") or intent.limit_price)
        fee_cost = 0.0
        fee = order.get("fee") or {}
        if isinstance(fee, dict) and fee.get("cost") is not None:
            fee_cost = float(fee["cost"])
        return OrderResult(
            status="filled" if filled > 0 else "submitted",
            price=price,
            qty=filled if filled > 0 else float(intent.qty),
            fee_usd=fee_cost,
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
