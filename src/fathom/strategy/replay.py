from __future__ import annotations

from datetime import datetime

from fathom.core.models import OrderBook
from fathom.strategy.marketdata import Bar, MemoryMarketData, Quote


class ReplayMarketData:
    """Historical view. Call `set_now` before each read so quotes cannot leak the future."""

    def __init__(
        self,
        bars: dict[tuple[str, str], list[Bar]] | None = None,
        quotes: dict[str, Quote] | None = None,
        books: dict[str, OrderBook] | None = None,
    ) -> None:
        self._inner = MemoryMarketData(bars=bars, quotes=quotes, books=books)
        self._now: datetime | None = None

    def set_now(self, now: datetime) -> None:
        self._now = now

    def closes(self, symbol: str, interval: str, limit: int, now: datetime) -> list[float]:
        return self._inner.closes(symbol, interval, limit, now)

    def quote(self, instrument: str) -> Quote | None:
        quote = self._inner.quote(instrument)
        if quote is None or self._now is None:
            return quote
        if quote.ts > self._now:
            return None
        return quote

    def book(self, instrument: str) -> OrderBook | None:
        return self._inner.book(instrument)
