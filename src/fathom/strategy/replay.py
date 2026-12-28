from __future__ import annotations

from bisect import bisect_right
from datetime import UTC, datetime

from fathom.core.models import OrderBook
from fathom.strategy.marketdata import Bar, MemoryMarketData, Quote


def _aware(ts: datetime) -> datetime:
    return ts if ts.tzinfo else ts.replace(tzinfo=UTC)


class ReplayMarketData:
    """Historical view. Call `set_now` before each read so quotes cannot leak the future."""

    def __init__(
        self,
        bars: dict[tuple[str, str], list[Bar]] | None = None,
        quotes: dict[str, Quote] | None = None,
        books: dict[str, OrderBook] | None = None,
    ) -> None:
        self._inner = MemoryMarketData(quotes=quotes, books=books)
        self._close_times: dict[tuple[str, str], list[datetime]] = {}
        self._closes: dict[tuple[str, str], list[float]] = {}
        self.bars: dict[tuple[str, str], list[Bar]] = dict(bars or {})
        for key, series in (bars or {}).items():
            ordered = sorted(series, key=lambda bar: _aware(bar.close_time))
            self._close_times[key] = [_aware(bar.close_time) for bar in ordered]
            self._closes[key] = [bar.close for bar in ordered]
        self._now: datetime | None = None

    def set_now(self, now: datetime) -> None:
        self._now = now

    def closes(self, symbol: str, interval: str, limit: int, now: datetime) -> list[float]:
        key = (symbol, interval)
        times = self._close_times.get(key)
        if not times or limit <= 0:
            return []
        end = bisect_right(times, _aware(now))
        return self._closes[key][max(0, end - limit) : end]

    def quote(self, instrument: str) -> Quote | None:
        quote = self._inner.quote(instrument)
        if quote is None or self._now is None:
            return quote
        if quote.ts > self._now:
            return None
        return quote

    def book(self, instrument: str) -> OrderBook | None:
        return self._inner.book(instrument)
