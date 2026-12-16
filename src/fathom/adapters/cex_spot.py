from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

from fathom.core.config import Settings, get_settings
from fathom.core.models import Market, MarketSnapshot, OrderBook, Resolution


class CexSpotAdapter:
    """Public spot klines adapter. market_id is the symbol, e.g. BTCUSDT."""

    venue = "cex_spot"

    def __init__(
        self,
        settings: Settings | None = None,
        client: httpx.Client | None = None,
        *,
        klines_by_symbol: dict[str, list[list[Any]]] | None = None,
        symbols: list[str] | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._client = client
        self._owns_client = client is None
        self._klines_by_symbol = klines_by_symbol
        self._symbols = symbols or self.settings.paper_symbol_list

    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=30.0)
        return self._client

    def close(self) -> None:
        if self._owns_client and self._client is not None:
            self._client.close()
            self._client = None

    def list_markets(self, *, limit: int = 100) -> list[Market]:
        out: list[Market] = []
        for symbol in self._symbols[:limit]:
            out.append(
                Market(
                    venue=self.venue,
                    market_id=symbol,
                    slug=symbol.lower(),
                    question=f"{symbol} spot",
                    category="crypto",
                    end_time=None,
                    raw={"symbol": symbol},
                )
            )
        return out

    def snapshot(self, market_id: str) -> MarketSnapshot:
        klines = self.get_klines(market_id, limit=2)
        close = float(klines[-1][4]) if klines else None
        return MarketSnapshot(
            venue=self.venue,
            market_id=market_id,
            yes_price=None,
            no_price=None,
            mid_price=close,
            volume_24h=None,
            liquidity=None,
            spread=None,
            captured_at=datetime.now(UTC),
            raw={"close": close},
        )

    def orderbook(self, market_id: str) -> OrderBook | None:
        return None

    def resolution(self, market_id: str) -> Resolution | None:
        return None

    def get_klines(
        self,
        symbol: str,
        *,
        interval: str = "1h",
        limit: int = 100,
        start_time_ms: int | None = None,
    ) -> list[list[Any]]:
        if self._klines_by_symbol is not None:
            rows = list(self._klines_by_symbol.get(symbol, []))
            if start_time_ms is not None:
                rows = [row for row in rows if int(row[0]) >= start_time_ms]
                return rows[:limit]
            return rows[-limit:]
        params: dict[str, Any] = {"symbol": symbol, "interval": interval, "limit": limit}
        if start_time_ms is not None:
            params["startTime"] = start_time_ms
        resp = self._http().get(f"{self.settings.cex_klines_base}/api/v3/klines", params=params)
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, list):
            raise ValueError(f"unexpected klines payload for {symbol}")
        return data
