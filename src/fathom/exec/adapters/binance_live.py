from __future__ import annotations

import math
import time
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from typing import Any

from fathom.core.config import Settings
from fathom.exec.types import OrderIntent, OrderResult


def _net_fill(
    filled: float,
    price: float,
    fees: list[dict[str, Any]],
    base: str,
    quote: str,
    side: str = "buy",
) -> tuple[float, float]:
    """Return (position quantity change, fee_usd) for base and quote currency fees."""
    net, fee_usd = filled, 0.0
    base_u = base.upper()
    quote_u = quote.upper()
    for f in fees:
        cost = float(f.get("cost") or 0)
        cur = str(f.get("currency") or "").upper()
        if cur == base_u:
            net += -cost if side == "buy" else cost
            fee_usd += cost * price
        elif cur == quote_u:
            fee_usd += cost
    return net, fee_usd


def _collect_fees(order: dict[str, Any]) -> list[dict[str, Any]]:
    fees = order.get("fees")
    if isinstance(fees, list) and fees:
        return [f for f in fees if isinstance(f, dict) and f.get("cost") is not None]
    fee = order.get("fee")
    if isinstance(fee, dict) and fee.get("cost") is not None:
        return [fee]
    return []


# Errors that Binance returns only when the order was not accepted.
_DEFINITIVE_REJECTIONS = {
    "InsufficientFunds",
    "InvalidOrder",
    "BadSymbol",
    "AuthenticationError",
    "PermissionDenied",
}
_TERMINAL = {"closed", "canceled", "cancelled", "expired", "rejected"}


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

    @staticmethod
    def _limit_price(ex: Any, market: str, price: float, side: str) -> float:
        """Round toward the conservative side so the price bound is never exceeded."""
        value = Decimal(str(price))
        if hasattr(ex, "market"):
            info = ex.market(market) or {}
            for f in (info.get("info") or {}).get("filters") or []:
                if f.get("filterType") == "PRICE_FILTER":
                    tick = Decimal(str(f.get("tickSize") or 0))
                    if tick > 0:
                        rounding = ROUND_FLOOR if side == "buy" else ROUND_CEILING
                        return float((value / tick).to_integral_value(rounding=rounding) * tick)
        if hasattr(ex, "price_to_precision"):
            rounded = float(ex.price_to_precision(market, price))
            if side == "buy" and rounded <= price:
                return rounded
            if side == "sell" and rounded >= price:
                return rounded
            raise ValueError("cannot round limit price conservatively")
        return price

    def _lookup(self, ex: Any, market: str, coid: str) -> dict[str, Any]:
        cid = coid[:36]
        if hasattr(ex, "privateGetOrder") and hasattr(ex, "parse_order"):
            raw = ex.privateGetOrder(
                {"symbol": market.replace("/", ""), "origClientOrderId": cid}
            )
            info = ex.market(market) if hasattr(ex, "market") else None
            return dict(ex.parse_order(raw, info))
        return dict(ex.fetch_order(None, market, {"origClientOrderId": cid}))

    def _trades_for_order(self, ex: Any, market: str, order_id: str) -> list[dict[str, Any]]:
        if not order_id or not hasattr(ex, "fetch_my_trades"):
            return []
        trades = ex.fetch_my_trades(market, None, None, {"orderId": order_id})
        return [t for t in trades if str(t.get("order") or "") == order_id]

    def _result(
        self,
        ex: Any,
        order: dict[str, Any],
        *,
        market: str,
        side: str,
        requested: float,
        limit: float,
        coid: str,
        allow_lookup: bool = True,
    ) -> OrderResult:
        def unknown(reason: str) -> OrderResult:
            return OrderResult(
                status="unknown",
                reject_reason=reason,
                venue_order_id=str(order.get("id") or "") or None,
            )

        if not isinstance(order, dict):
            order = {}
            return unknown("invalid_order_response")
        status = str(order.get("status") or "").lower()
        filled_raw = order.get("filled")
        if filled_raw is None or (status and status not in _TERMINAL):
            if allow_lookup:
                try:
                    if status == "open":
                        try:
                            ex.cancel_order(order.get("id"), market)
                        except Exception:  # noqa: BLE001
                            pass
                    fetched = self._lookup(ex, market, coid)
                    return self._result(
                        ex,
                        fetched,
                        market=market,
                        side=side,
                        requested=requested,
                        limit=limit,
                        coid=coid,
                        allow_lookup=False,
                    )
                except Exception as exc:  # noqa: BLE001
                    return unknown(f"order_unconfirmed:{exc}")
            return unknown("order_unconfirmed")

        try:
            filled = float(filled_raw)
            if not math.isfinite(filled) or filled < 0:
                return unknown("invalid_fill_quantity")
            order_id = str(order.get("id") or "")
            if filled == 0:
                return OrderResult(
                    status="rejected",
                    reject_reason="ioc_unfilled",
                    venue_order_id=order_id or None,
                )
            fees = _collect_fees(order)
            average = order.get("average")
            cost = order.get("cost")
            trades: list[dict[str, Any]] = []
            if (not fees or (average is None and cost is None)) and hasattr(ex, "fetch_my_trades"):
                trades = self._trades_for_order(ex, market, order_id)
                if trades:
                    trade_qty = sum(float(t.get("amount") or 0) for t in trades)
                    if abs(trade_qty - filled) > max(1e-10, filled * 1e-8):
                        return unknown("incomplete_order_trades")
                    cost = sum(
                        float(t.get("cost") or float(t["price"]) * float(t["amount"]))
                        for t in trades
                    )
                    average = float(cost) / filled
                    if not fees:
                        for t in trades:
                            fees.extend(_collect_fees(t))
            if average is not None:
                price = float(average)
            elif cost is not None:
                price = float(cost) / filled
            else:
                return unknown("missing_fill_price")
            if not math.isfinite(price) or price <= 0:
                return unknown("missing_fill_price")
            if not fees and hasattr(ex, "fetch_my_trades"):
                # Binance FULL responses include fills even when commission is zero.
                info = order.get("info") or {}
                if not (isinstance(info, dict) and info.get("fills")) and not trades:
                    return unknown("missing_fill_fees")

            base, quote = self._base_quote(market)
            net_qty, fee_usd = _net_fill(filled, price, fees, base, quote, side)
            fee_by_asset: dict[str, float] = {}
            for f in fees:
                cur = str(f.get("currency") or "").upper()
                amount = float(f.get("cost") or 0)
                if amount == 0:
                    continue
                fee_by_asset[cur] = fee_by_asset.get(cur, 0.0) + amount
                if cur not in {base.upper(), quote.upper()}:
                    ticker = ex.fetch_ticker(f"{cur}/{quote}")
                    third = float(ticker.get("last") or ticker.get("close") or 0)
                    if third <= 0:
                        return unknown(f"unknown_fee_currency:{cur}")
                    fee_usd += amount * third
            if net_qty <= 0:
                return unknown("invalid_net_quantity")
            quote_cost = float(cost) if cost is not None else filled * price
            detail = {
                "gross_qty": filled,
                "quote_cost": quote_cost,
                "fees": fee_by_asset,
                "limit_price": limit,
                "order_type": "limit_ioc",
            }
            full = filled >= requested - max(1e-12, requested * 1e-9)
            return OrderResult(
                status="filled" if full or status == "closed" else "partial",
                price=price,
                qty=net_qty,
                fee_usd=fee_usd,
                slippage_usd=0.0,
                venue_order_id=order_id,
                venue_fill_id=order_id,
                fill_model="binance_limit_ioc",
                raw={"venue_detail": detail},
            )
        except Exception as exc:  # noqa: BLE001
            return unknown(f"order_details_unavailable:{exc}")

    def place(self, intent: OrderIntent) -> OrderResult:
        if not self.settings.binance_api_key or not self.settings.binance_api_secret:
            return OrderResult(status="rejected", reject_reason="missing_binance_keys")
        if intent.lane != "CRYPTO" or intent.venue not in {"cex_spot", "binance"}:
            return OrderResult(status="rejected", reject_reason="live_venue_unsupported")
        market = self._market_symbol(intent.symbol_or_market)
        base, quote = self._base_quote(market)
        qty = float(intent.qty)
        try:
            ex = self._ex()
            limit = self._limit_price(ex, market, float(intent.limit_price), intent.side)
            if not math.isfinite(limit) or limit <= 0:
                return OrderResult(status="rejected", reject_reason="invalid_limit_price")
            bal = ex.fetch_balance()
            free = bal.get("free") or {}
            if intent.side == "sell":
                available = float(free.get(base) or 0.0)
                if available + max(1e-12, qty * 1e-9) < qty:
                    return OrderResult(status="rejected", reject_reason="insufficient_balance")
            else:
                cap = min(float(intent.notional_usd), self.settings.exec_live_max_order_usd)
                qty = min(qty, cap / limit)
            qty = float(ex.amount_to_precision(market, qty))
            if qty <= 0:
                return OrderResult(status="rejected", reject_reason="qty_below_precision")
            from fathom.exec.market_rules import MarketRulesError, rules_for

            try:
                rules = rules_for(intent.symbol_or_market)
            except MarketRulesError:
                return OrderResult(status="rejected", reject_reason="rules_unavailable")
            if not rules.tradable(qty, limit):
                return OrderResult(status="rejected", reject_reason="below_min_notional")
            if intent.side == "buy" and float(free.get(quote) or 0.0) + 1e-9 < qty * limit:
                return OrderResult(status="rejected", reject_reason="insufficient_balance")
        except Exception as exc:  # noqa: BLE001 — nothing has been sent yet
            return OrderResult(status="rejected", reject_reason=f"preflight:{exc}")

        quote_meta = intent.meta.get("quote")
        if isinstance(quote_meta, dict):
            try:
                age = time.time() - float(quote_meta["captured_ts"])
            except (KeyError, TypeError, ValueError):
                return OrderResult(status="rejected", reject_reason="quote_unavailable")
            if age > 30.0:
                return OrderResult(status="rejected", reject_reason="stale_quote")

        try:
            order = ex.create_order(
                market,
                "limit",
                intent.side,
                qty,
                limit,
                {
                    "clientOrderId": intent.client_order_id[:36],
                    "timeInForce": "IOC",
                    "newOrderRespType": "FULL",
                },
            )
        except Exception as exc:  # noqa: BLE001
            names = {cls.__name__ for cls in type(exc).__mro__}
            if names & _DEFINITIVE_REJECTIONS and "DuplicateOrderId" not in names:
                return OrderResult(status="rejected", reject_reason=f"binance:{exc}")
            recovered = self.query_order(
                intent.symbol_or_market,
                intent.client_order_id,
                side=intent.side,
                qty=qty,
                limit_price=limit,
            )
            if recovered.status == "unknown":
                return OrderResult(
                    status="unknown",
                    reject_reason=f"binance_unknown:{exc}",
                    venue_order_id=recovered.venue_order_id,
                )
            return recovered
        return self._result(
            ex,
            order,
            market=market,
            side=intent.side,
            requested=qty,
            limit=limit,
            coid=intent.client_order_id,
        )

    def query_order(
        self,
        symbol: str,
        coid: str,
        *,
        side: str,
        qty: float,
        limit_price: float,
    ) -> OrderResult:
        """Look up an order without resubmitting it. Not found remains unknown."""
        try:
            ex = self._ex()
            market = self._market_symbol(symbol)
            order = self._lookup(ex, market, coid)
            reported = order.get("clientOrderId")
            info = order.get("info") or {}
            if isinstance(info, dict) and info.get("origClientOrderId"):
                reported = info["origClientOrderId"]
            if reported and str(reported) != coid[:36]:
                return OrderResult(status="unknown", reject_reason="client_order_id_mismatch")
            if order.get("side") and str(order["side"]).lower() != side:
                return OrderResult(status="unknown", reject_reason="order_side_mismatch")
            return self._result(
                ex,
                order,
                market=market,
                side=side,
                requested=float(order.get("amount") or qty),
                limit=limit_price,
                coid=coid,
                allow_lookup=False,
            )
        except Exception as exc:  # noqa: BLE001
            return OrderResult(status="unknown", reject_reason=f"order_unconfirmed:{exc}")

    def fetch_balances(self) -> dict[str, float]:
        bal = self._ex().fetch_balance()
        total = bal.get("total")
        if not isinstance(total, dict):
            raise RuntimeError("exchange balance response has no totals")
        return {str(k).upper(): float(v or 0.0) for k, v in total.items() if v is not None}

    def fetch_trades(self, symbol: str, since_ms: int) -> list[dict[str, Any]]:
        ex = self._ex()
        market = self._market_symbol(symbol)
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        params: dict[str, Any] = {}
        since: int | None = since_ms
        for _ in range(100):
            page = list(ex.fetch_my_trades(market, since, 1000, params))
            added = 0
            for trade in page:
                tid = str(trade.get("id"))
                if tid not in seen:
                    seen.add(tid)
                    out.append(trade)
                    added += 1
            if len(page) < 1000:
                return out
            if added == 0:
                raise RuntimeError(f"trade pagination stalled for {symbol}")
            last = max(int(t["id"]) for t in page)
            params = {"fromId": last + 1}
            since = None
        raise RuntimeError(f"too many trades to reconcile for {symbol}")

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
