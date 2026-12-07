from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import httpx

from fathom.core.config import Settings, get_settings
from fathom.core.models import Market, MarketSnapshot, OrderBook, Resolution


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _as_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class PolymarketAdapter:
    venue = "polymarket"

    def __init__(
        self,
        settings: Settings | None = None,
        client: httpx.Client | None = None,
        *,
        markets_payload: list[dict[str, Any]] | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._client = client
        self._owns_client = client is None
        self._markets_payload = markets_payload

    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=30.0)
        return self._client

    def close(self) -> None:
        if self._owns_client and self._client is not None:
            self._client.close()
            self._client = None

    def list_markets(self, *, limit: int = 100) -> list[Market]:
        if self._markets_payload is not None:
            rows = self._markets_payload[:limit]
        else:
            resp = self._http().get(
                f"{self.settings.polymarket_gamma_base}/markets",
                params={"limit": limit, "active": "true", "closed": "false"},
            )
            resp.raise_for_status()
            rows = resp.json()
            if not isinstance(rows, list):
                rows = rows.get("data", [])
        return [self._to_market(row) for row in rows]

    def snapshot(self, market_id: str) -> MarketSnapshot:
        market = self._fetch_market(market_id)
        yes_price = self._yes_price(market)
        no_price = 1.0 - yes_price if yes_price is not None else None
        liquidity = _as_float(market.get("liquidityNum") or market.get("liquidity"))
        volume = _as_float(market.get("volume24hr") or market.get("volumeNum"))
        book = self.orderbook(market_id)
        spread = book.spread if book else None
        return MarketSnapshot(
            venue=self.venue,
            market_id=str(market.get("conditionId") or market.get("id") or market_id),
            yes_price=yes_price,
            no_price=no_price,
            mid_price=yes_price,
            volume_24h=volume,
            liquidity=liquidity,
            spread=spread,
            captured_at=datetime.now(UTC),
            raw=market,
        )

    def orderbook(self, market_id: str) -> OrderBook | None:
        token_id = self._token_id(market_id)
        if not token_id:
            return None
        if self._markets_payload is not None:
            # Fixture mode: derive from market raw if present
            market = self._fetch_market(market_id)
            best_bid = _as_float(market.get("bestBid"))
            best_ask = _as_float(market.get("bestAsk"))
            spread = None
            if best_bid is not None and best_ask is not None:
                spread = max(0.0, best_ask - best_bid)
            return OrderBook(
                venue=self.venue,
                market_id=market_id,
                best_bid=best_bid,
                best_ask=best_ask,
                spread=spread,
                raw={"token_id": token_id},
            )
        resp = self._http().get(
            f"{self.settings.polymarket_clob_base}/book",
            params={"token_id": token_id},
        )
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        data = resp.json()
        bids = data.get("bids") or []
        asks = data.get("asks") or []
        best_bid = _as_float(bids[0].get("price")) if bids else None
        best_ask = _as_float(asks[0].get("price")) if asks else None
        spread = None
        if best_bid is not None and best_ask is not None:
            spread = max(0.0, best_ask - best_bid)
        return OrderBook(
            venue=self.venue,
            market_id=market_id,
            best_bid=best_bid,
            best_ask=best_ask,
            spread=spread,
            raw=data,
        )

    def resolution(self, market_id: str) -> Resolution | None:
        market = self._fetch_market(market_id)
        if not market.get("closed") and not market.get("umaResolutionStatus"):
            # still open
            if not market.get("resolved"):
                return None
        outcome_raw = str(market.get("outcome") or market.get("winner") or "").lower()
        if outcome_raw in {"yes", "y", "1", "true"}:
            outcome = "yes"
        elif outcome_raw in {"no", "n", "0", "false"}:
            outcome = "no"
        else:
            # Some gamma payloads use outcomes arrays
            prices = market.get("outcomePrices")
            if isinstance(prices, str):
                try:
                    prices = json.loads(prices)
                except json.JSONDecodeError:
                    prices = None
            if isinstance(prices, list) and len(prices) >= 2:
                try:
                    y, n = float(prices[0]), float(prices[1])
                    if y >= 0.99:
                        outcome = "yes"
                    elif n >= 0.99:
                        outcome = "no"
                    else:
                        outcome = "unknown"
                except (TypeError, ValueError):
                    outcome = "unknown"
            else:
                outcome = "unknown"
        return Resolution(
            venue=self.venue,
            market_id=market_id,
            outcome=outcome,  # type: ignore[arg-type]
            resolved_at=_parse_dt(market.get("closedTime") or market.get("updatedAt")),
            raw=market,
        )

    def _fetch_market(self, market_id: str) -> dict[str, Any]:
        if self._markets_payload is not None:
            for row in self._markets_payload:
                mid = str(row.get("conditionId") or row.get("id") or "")
                if mid == market_id:
                    return row
            raise KeyError(f"market not in fixtures: {market_id}")
        resp = self._http().get(f"{self.settings.polymarket_gamma_base}/markets/{market_id}")
        if resp.status_code == 404:
            # try query by condition id
            resp = self._http().get(
                f"{self.settings.polymarket_gamma_base}/markets",
                params={"condition_ids": market_id},
            )
            resp.raise_for_status()
            data = resp.json()
            rows = data if isinstance(data, list) else data.get("data", [])
            if not rows:
                raise KeyError(market_id)
            return rows[0]
        resp.raise_for_status()
        return resp.json()

    def _to_market(self, row: dict[str, Any]) -> Market:
        market_id = str(row.get("conditionId") or row.get("id"))
        return Market(
            venue=self.venue,
            market_id=market_id,
            slug=row.get("slug"),
            question=str(row.get("question") or row.get("title") or market_id),
            category=row.get("category") or row.get("groupItemTitle"),
            end_time=_parse_dt(row.get("endDate") or row.get("endDateIso")),
            raw=row,
        )

    def _yes_price(self, market: dict[str, Any]) -> float | None:
        prices = market.get("outcomePrices")
        if isinstance(prices, str):
            try:
                prices = json.loads(prices)
            except json.JSONDecodeError:
                prices = None
        if isinstance(prices, list) and prices:
            return _as_float(prices[0])
        return _as_float(market.get("lastTradePrice") or market.get("bestBid"))

    def _token_id(self, market_id: str) -> str | None:
        market = self._fetch_market(market_id)
        tokens = market.get("clobTokenIds")
        if isinstance(tokens, str):
            try:
                tokens = json.loads(tokens)
            except json.JSONDecodeError:
                tokens = None
        if isinstance(tokens, list) and tokens:
            return str(tokens[0])
        return None
