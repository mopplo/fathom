from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from fathom.adapters.cex_spot import CexSpotAdapter
from fathom.adapters.polymarket import PolymarketAdapter
from fathom.core.models import OrderBook


@dataclass(frozen=True)
class Bar:
    open_time: datetime
    close_time: datetime
    close: float
    open: float | None = None


@dataclass(frozen=True)
class Quote:
    instrument: str
    bid: float | None
    ask: float | None
    mid: float | None
    ts: datetime


class MarketDataView(Protocol):
    def closes(self, symbol: str, interval: str, limit: int, now: datetime) -> list[float]: ...

    def quote(self, instrument: str) -> Quote | None: ...

    def book(self, instrument: str) -> OrderBook | None: ...


def _aware(ts: datetime) -> datetime:
    if ts.tzinfo is None:
        return ts.replace(tzinfo=UTC)
    return ts


class MemoryMarketData:
    """In-memory bars, quotes, and books for tests and replay."""

    def __init__(
        self,
        bars: dict[tuple[str, str], list[Bar]] | None = None,
        quotes: dict[str, Quote] | None = None,
        books: dict[str, OrderBook] | None = None,
    ) -> None:
        self._bars = bars or {}
        self._quotes = quotes or {}
        self._books = books or {}

    def closes(self, symbol: str, interval: str, limit: int, now: datetime) -> list[float]:
        now = _aware(now)
        closed = [
            bar
            for bar in self._bars.get((symbol, interval), [])
            if _aware(bar.close_time) <= now
        ]
        closed.sort(key=lambda bar: bar.close_time)
        return [bar.close for bar in closed[-limit:]]

    def quote(self, instrument: str) -> Quote | None:
        return self._quotes.get(instrument)

    def book(self, instrument: str) -> OrderBook | None:
        return self._books.get(instrument)


def bar_close_time_ms(row: list) -> datetime:
    return datetime.fromtimestamp(int(row[6]) / 1000, UTC)


class LiveMarketData:
    """Wraps venue adapters. `closes` never returns a candle that is still open."""

    def __init__(
        self,
        cex: CexSpotAdapter | None = None,
        pred: PolymarketAdapter | None = None,
    ) -> None:
        self.cex = cex
        self.pred = pred

    def closes(self, symbol: str, interval: str, limit: int, now: datetime) -> list[float]:
        if self.cex is None:
            return []
        now = _aware(now)
        rows = self.cex.get_klines(symbol, interval=interval, limit=max(limit + 1, 1))
        closed: list[tuple[datetime, float]] = []
        for row in rows:
            if len(row) < 7:
                continue
            close_time = bar_close_time_ms(row)
            if close_time <= now:
                closed.append((close_time, float(row[4])))
        closed.sort(key=lambda item: item[0])
        return [price for _, price in closed[-limit:]]

    def quote(self, instrument: str) -> Quote | None:
        venue, _, ident = instrument.partition(":")
        if venue == "binance" and self.cex is not None:
            snap = self.cex.snapshot(ident)
            return Quote(
                instrument=instrument,
                bid=None,
                ask=None,
                mid=snap.mid_price,
                ts=snap.captured_at,
            )
        if venue == "polymarket" and self.pred is not None:
            book = self.pred.orderbook(ident)
            if book is None:
                return None
            mid = None
            if book.best_bid is not None and book.best_ask is not None:
                mid = (book.best_bid + book.best_ask) / 2
            return Quote(
                instrument=instrument,
                bid=book.best_bid,
                ask=book.best_ask,
                mid=mid,
                ts=datetime.now(UTC),
            )
        return None

    def book(self, instrument: str) -> OrderBook | None:
        venue, _, ident = instrument.partition(":")
        if venue == "polymarket" and self.pred is not None:
            return self.pred.orderbook(ident)
        if venue == "binance" and self.cex is not None:
            return self.cex.orderbook(ident)
        return None
