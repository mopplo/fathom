from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from fathom.adapters.polymarket import PolymarketAdapter
from fathom.core.config import Settings
from fathom.core.fees import polymarket_fee, polymarket_fee_rate
from fathom.portfolio.risk import MAX_QUOTE_AGE_S

logger = logging.getLogger("fathom.exec.quotes")

# Maximum distance from the best current price that an immediate order may walk.
MAX_EXECUTION_SLIPPAGE = 0.005


class QuoteError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class Quote:
    bids: list[list[float]]
    asks: list[list[float]]
    captured_at: float
    source: str
    fee_rate: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def age(self, now: float | None = None) -> float:
        return max(0.0, (time.time() if now is None else now) - self.captured_at)


def _levels(raw: Any, *, polymarket: bool, descending: bool) -> list[list[float]]:
    out: list[list[float]] = []
    if not isinstance(raw, list):
        return out
    for row in raw:
        try:
            if polymarket:
                price, qty = float(row["price"]), float(row["size"])
            else:
                price, qty = float(row[0]), float(row[1])
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        if math.isfinite(price) and math.isfinite(qty) and price > 0 and qty > 0:
            out.append([price, qty])
    return sorted(out, key=lambda x: x[0], reverse=descending)


def check_fresh(quote: Quote) -> float:
    now = time.time()
    if not math.isfinite(quote.captured_at) or quote.captured_at - now > MAX_QUOTE_AGE_S:
        raise QuoteError("quote_unavailable")
    age = quote.age(now)
    if age > MAX_QUOTE_AGE_S:
        raise QuoteError("stale_quote")
    return age


class QuoteProvider:
    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self.settings = settings
        self.client = client

    def fetch(self, lane: str, venue: str, symbol: str) -> Quote:
        try:
            if self.client is not None:
                quote = self._fetch(self.client, lane, venue, symbol)
            else:
                with httpx.Client(timeout=10.0) as client:
                    quote = self._fetch(client, lane, venue, symbol)
        except QuoteError:
            raise
        except Exception as exc:
            logger.warning("quote fetch failed for %s %s: %s", venue, symbol, exc)
            raise QuoteError("quote_unavailable") from exc
        if not quote.bids or not quote.asks:
            raise QuoteError("quote_unavailable")
        if quote.bids[0][0] > quote.asks[0][0]:
            raise QuoteError("quote_unavailable")
        check_fresh(quote)
        return quote

    def _fetch(self, client: httpx.Client, lane: str, venue: str, symbol: str) -> Quote:
        if lane == "CRYPTO" and venue in {"cex_spot", "binance"}:
            # Start time is a conservative timestamp: Binance spot depth has none.
            started = time.time()
            resp = client.get(
                f"{self.settings.cex_klines_base}/api/v3/depth",
                params={"symbol": symbol, "limit": 100},
            )
            resp.raise_for_status()
            data = resp.json()
            captured = started
            date = resp.headers.get("date")
            if date:
                server = parsedate_to_datetime(date).timestamp()
                # HTTP dates are truncated to whole seconds.
                if started - server > 2.0:
                    captured = server
            return Quote(
                bids=_levels(data.get("bids"), polymarket=False, descending=True),
                asks=_levels(data.get("asks"), polymarket=False, descending=False),
                captured_at=captured,
                source="binance_depth",
            )
        if lane == "PRED" and venue == "polymarket":
            adapter = PolymarketAdapter(self.settings, client=client)
            market = adapter._fetch_market(symbol)
            if market.get("closed") or market.get("acceptingOrders") is False:
                raise QuoteError("market_closed")
            token = adapter._token_id(symbol)
            if not token:
                raise QuoteError("quote_unavailable")
            rate = polymarket_fee_rate(market)
            if rate is None:
                raise QuoteError("fee_unavailable")
            started = time.time()
            resp = client.get(
                f"{self.settings.polymarket_clob_base}/book", params={"token_id": token}
            )
            resp.raise_for_status()
            data = resp.json()
            ts = data.get("timestamp")
            if ts is None:
                raise QuoteError("quote_unavailable")
            stamp = float(ts)
            if stamp > 1e11:
                stamp /= 1000.0
            return Quote(
                bids=_levels(data.get("bids"), polymarket=True, descending=True),
                asks=_levels(data.get("asks"), polymarket=True, descending=False),
                captured_at=min(started, stamp) if stamp - started <= MAX_QUOTE_AGE_S else stamp,
                source="polymarket_clob",
                fee_rate=rate,
                extra={"token_id": token},
            )
        raise QuoteError("quote_unavailable")


def price_intent(intent: Any, quote: Quote, settings: Settings) -> Any:
    """Reprice an intent against the current book. Buys keep their dollar size."""
    from dataclasses import replace

    age = check_fresh(quote)
    if not quote.bids or not quote.asks:
        raise QuoteError("quote_unavailable")
    bid, ask = quote.bids[0][0], quote.asks[0][0]
    meta = dict(intent.meta)
    meta.pop("book", None)
    meta["signal_price"] = float(meta.get("signal_price") or intent.limit_price)
    meta["book"] = {"bids": quote.bids, "asks": quote.asks}
    meta["quote"] = {
        "source": quote.source,
        "captured_at": datetime.fromtimestamp(quote.captured_at, UTC).isoformat(),
        "captured_ts": quote.captured_at,
        "age_s": age,
        "best_bid": bid,
        "best_ask": ask,
    }
    meta["execution_model"] = "current_book_v1"

    if intent.side == "buy":
        best = ask
        limit = ask * (1.0 + MAX_EXECUTION_SLIPPAGE)
    else:
        best = bid
        limit = bid * (1.0 - MAX_EXECUTION_SLIPPAGE)

    if intent.lane == "PRED":
        if quote.fee_rate is None:
            raise QuoteError("fee_unavailable")
        meta["polymarket_fee_rate"] = quote.fee_rate
        if intent.side == "buy":
            # Prediction-market ticks are absolute; 0.5% can be less than one tick.
            limit = min(max(limit, ask + 0.01), 0.999)
            if intent.strategy == "pred_edge_paper" and meta.get("p") is not None:
                if ask - bid > settings.max_spread + 1e-12:
                    raise QuoteError("spread")
                p = float(meta["p"])

                def acceptable(price: float) -> bool:
                    fee = polymarket_fee(1.0, price, float(quote.fee_rate or 0.0))
                    return p - price - fee >= settings.pred_edge_min - 1e-12

                if not acceptable(ask):
                    raise QuoteError("no_edge_after_cost")
                # Walk only levels that still leave the required edge after fees.
                allowed = ask
                for price, _ in quote.asks:
                    if price > limit + 1e-12:
                        break
                    if not acceptable(price):
                        break
                    allowed = price
                limit = allowed
        else:
            limit = max(min(limit, bid - 0.01), 0.0001)

    if intent.side == "buy":
        notional = float(intent.notional_usd)
        qty = notional / best
    else:
        qty = float(intent.qty)
        notional = qty * best
    return replace(
        intent,
        qty=qty,
        limit_price=limit,
        notional_usd=notional,
        quote_age_s=age,
        meta=meta,
    )
