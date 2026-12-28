from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

import httpx

from fathom.adapters.categories import classify_market
from fathom.core.config import Settings, get_settings
from fathom.core.models import Market, MarketSnapshot, OrderBook, Resolution

logger = logging.getLogger("fathom.polymarket")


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


def _is_condition_id(market_id: str) -> bool:
    return market_id.startswith("0x") and len(market_id) >= 10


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
        self._cache: dict[str, dict[str, Any]] = {}

    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=30.0)
        return self._client

    def close(self) -> None:
        if self._owns_client and self._client is not None:
            self._client.close()
            self._client = None

    def _remember(self, row: dict[str, Any]) -> None:
        keys = {
            str(row.get("conditionId") or ""),
            str(row.get("id") or ""),
            str(row.get("slug") or ""),
        }
        for key in keys:
            if key:
                self._cache[key] = row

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
        markets: list[Market] = []
        for row in rows:
            self._remember(row)
            markets.append(self._to_market(row))
        return markets

    def list_tradable_markets(
        self,
        *,
        target: int | None = None,
        max_pages: int | None = None,
        page_size: int | None = None,
        now: datetime | None = None,
        max_hours: float | None = None,
    ) -> list[Market]:
        """Page Gamma markets ordered by volume until enough mid-price names exist."""
        target = target if target is not None else self.settings.scan_target_markets
        max_pages = max_pages if max_pages is not None else self.settings.scan_max_pages
        page_size = page_size if page_size is not None else self.settings.scan_page_size
        current = now or datetime.now(UTC)

        if self._markets_payload is not None:
            out: list[Market] = []
            for row in self._markets_payload:
                self._remember(row)
                market = self._to_market(row)
                if self._in_price_band(row):
                    out.append(market)
                if len(out) >= target:
                    break
            return out

        end_min = current.timestamp() + self.settings.min_hours_to_end * 3600
        horizon = self.settings.max_hours_to_end
        if max_hours is not None:
            horizon = min(horizon, max_hours)
        end_max = current.timestamp() + horizon * 3600
        end_date_min = datetime.fromtimestamp(end_min, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        end_date_max = datetime.fromtimestamp(end_max, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

        collected: list[Market] = []
        seen: set[str] = set()
        order_field = "volume24hr"
        for page in range(max_pages):
            params: dict[str, Any] = {
                "limit": page_size,
                "offset": page * page_size,
                "active": "true",
                "closed": "false",
                "order": order_field,
                "ascending": "false",
                "liquidity_num_min": self.settings.min_liquidity,
                "volume_num_min": self.settings.min_volume_24h,
                "end_date_min": end_date_min,
                "end_date_max": end_date_max,
            }
            resp = self._http().get(
                f"{self.settings.polymarket_gamma_base}/markets",
                params=params,
            )
            if resp.status_code == 422 and order_field == "volume24hr":
                order_field = "volume_num"
                params["order"] = order_field
                resp = self._http().get(
                    f"{self.settings.polymarket_gamma_base}/markets",
                    params=params,
                )
            resp.raise_for_status()
            rows = resp.json()
            if not isinstance(rows, list):
                rows = rows.get("data", []) or rows.get("markets", [])
            if not rows:
                break
            for row in rows:
                self._remember(row)
                market = self._to_market(row)
                if market.market_id in seen:
                    continue
                if not self._in_price_band(row):
                    continue
                seen.add(market.market_id)
                collected.append(market)
                if len(collected) >= target:
                    return collected
            if len(rows) < page_size:
                break
        return collected

    def _in_price_band(self, row: dict[str, Any]) -> bool:
        yes = self._yes_price(row)
        if yes is None:
            return False
        return self.settings.min_price <= yes <= self.settings.max_price

    def current_prices(self, market_ids: list[str]) -> dict[str, MarketSnapshot]:
        """Fetch current prices directly, including markets that are no longer candidates."""
        out: dict[str, MarketSnapshot] = {}
        wanted = list(dict.fromkeys(market_ids))

        def keep(rows: list[dict[str, Any]]) -> None:
            for row in rows:
                keys = [str(row.get(k) or "") for k in ("conditionId", "id", "slug")]
                for mid in wanted:
                    if mid not in keys or mid in out:
                        continue
                    try:
                        prices = row.get("outcomePrices")
                        if isinstance(prices, str):
                            prices = json.loads(prices)
                        if isinstance(prices, list) and prices:
                            yes = _as_float(prices[0])
                        else:
                            yes = self._yes_price(row)
                    except (TypeError, ValueError):
                        yes = None
                    if yes is None or not 0.0 <= yes <= 1.0:
                        continue
                    bid = _as_float(row.get("bestBid"))
                    ask = _as_float(row.get("bestAsk"))
                    out[mid] = MarketSnapshot(
                        venue=self.venue,
                        market_id=mid,
                        yes_price=yes,
                        no_price=1.0 - yes,
                        mid_price=yes,
                        spread=max(0.0, ask - bid) if bid is not None and ask is not None else None,
                        captured_at=datetime.now(UTC),
                        raw={"source": "position_mark"},
                    )

        if self._markets_payload is not None:
            keep(self._markets_payload)
            return out

        conditions = [m for m in wanted if _is_condition_id(m)]
        for i in range(0, len(conditions), 20):
            chunk = conditions[i : i + 20]
            for closed in ("false", "true"):
                missing = [m for m in chunk if m not in out]
                if not missing:
                    break
                params = [("condition_ids", m) for m in missing]
                params += [("closed", closed), ("limit", str(len(missing)))]
                try:
                    resp = self._http().get(
                        f"{self.settings.polymarket_gamma_base}/markets", params=params
                    )
                    resp.raise_for_status()
                    data = resp.json()
                    rows = data if isinstance(data, list) else data.get("data", [])
                    keep(rows or [])
                except Exception:
                    logger.warning("polymarket mark fetch failed", exc_info=True)

        for mid in wanted:
            if mid in out or _is_condition_id(mid):
                continue
            try:
                keep([self._fetch_market(mid)])
            except Exception:
                logger.warning("polymarket mark fetch failed for %s", mid, exc_info=True)
        return out

    def snapshot(self, market_id: str, *, raw: dict[str, Any] | None = None) -> MarketSnapshot:
        market = raw or self._fetch_market(market_id)
        self._remember(market)
        yes_price = self._yes_price(market)
        no_price = 1.0 - yes_price if yes_price is not None else None
        liquidity = _as_float(market.get("liquidityNum") or market.get("liquidity"))
        volume = _as_float(market.get("volume24hr") or market.get("volumeNum"))
        # Prefer list payload bid/ask when present to avoid extra CLOB calls during scan.
        best_bid = _as_float(market.get("bestBid"))
        best_ask = _as_float(market.get("bestAsk"))
        spread = None
        if best_bid is not None and best_ask is not None:
            spread = max(0.0, best_ask - best_bid)
        else:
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
        if self._markets_payload is not None or market_id in self._cache:
            market = self._fetch_market(market_id)
            best_bid = _as_float(market.get("bestBid"))
            best_ask = _as_float(market.get("bestAsk"))
            spread = None
            if best_bid is not None and best_ask is not None:
                spread = max(0.0, best_ask - best_bid)
            if best_bid is not None or best_ask is not None:
                return OrderBook(
                    venue=self.venue,
                    market_id=market_id,
                    best_bid=best_bid,
                    best_ask=best_ask,
                    spread=spread,
                    raw={"token_id": token_id, "source": "gamma"},
                )
        resp = self._http().get(
            f"{self.settings.polymarket_clob_base}/book",
            params={"token_id": token_id},
        )
        if resp.status_code in {404, 422}:
            return None
        resp.raise_for_status()
        data = resp.json()
        # CLOB lists bids ascending and asks descending, so the best level is last.
        bid_prices = [p for p in (_as_float(b.get("price")) for b in data.get("bids") or []) if p]
        ask_prices = [p for p in (_as_float(a.get("price")) for a in data.get("asks") or []) if p]
        best_bid = max(bid_prices) if bid_prices else None
        best_ask = min(ask_prices) if ask_prices else None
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
        try:
            market = self._fetch_market(market_id)
        except KeyError:
            logger.warning("market not found for resolution: %s", market_id)
            return None
        if not market.get("closed") and not market.get("umaResolutionStatus"):
            if not market.get("resolved"):
                return None
        outcome_raw = str(market.get("outcome") or market.get("winner") or "").lower()
        if outcome_raw in {"yes", "y", "1", "true"}:
            outcome = "yes"
        elif outcome_raw in {"no", "n", "0", "false"}:
            outcome = "no"
        else:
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
        if market_id in self._cache:
            return self._cache[market_id]
        if self._markets_payload is not None:
            for row in self._markets_payload:
                keys = {
                    str(row.get("conditionId") or ""),
                    str(row.get("id") or ""),
                    str(row.get("slug") or ""),
                }
                if market_id in keys:
                    self._remember(row)
                    return row
            raise KeyError(f"market not in fixtures: {market_id}")

        # Gamma path /markets/{id} expects Gamma market id/slug, NOT conditionId (0x...).
        if _is_condition_id(market_id):
            row = self._fetch_by_condition_id(market_id)
            self._remember(row)
            return row

        resp = self._http().get(f"{self.settings.polymarket_gamma_base}/markets/{market_id}")
        if resp.status_code in {404, 422}:
            row = self._fetch_by_condition_id(market_id)
            self._remember(row)
            return row
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, list):
            if not data:
                raise KeyError(market_id)
            row = data[0]
        else:
            row = data
        self._remember(row)
        return row

    def _fetch_by_condition_id(self, condition_id: str) -> dict[str, Any]:
        # Gamma omits closed markets unless closed=true, which settle needs.
        queries: list[dict[str, Any]] = [
            {"condition_ids": condition_id},
            {"condition_ids": condition_id, "closed": "true"},
        ]
        for params in queries:
            resp = self._http().get(
                f"{self.settings.polymarket_gamma_base}/markets",
                params=params,
            )
            resp.raise_for_status()
            data = resp.json()
            rows = data if isinstance(data, list) else data.get("data", []) or []
            if rows:
                return rows[0]
        raise KeyError(condition_id)

    def _to_market(self, row: dict[str, Any]) -> Market:
        market_id = str(row.get("conditionId") or row.get("id"))
        return Market(
            venue=self.venue,
            market_id=market_id,
            slug=row.get("slug"),
            question=str(row.get("question") or row.get("title") or market_id),
            category=classify_market(row),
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
