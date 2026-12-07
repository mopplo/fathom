from typing import Protocol

from fathom.core.models import Market, MarketSnapshot, OrderBook, Resolution


class MarketAdapter(Protocol):
    venue: str

    def list_markets(self, *, limit: int = 100) -> list[Market]: ...

    def snapshot(self, market_id: str) -> MarketSnapshot: ...

    def orderbook(self, market_id: str) -> OrderBook | None: ...

    def resolution(self, market_id: str) -> Resolution | None: ...
