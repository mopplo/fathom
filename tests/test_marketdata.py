from datetime import UTC, datetime, timedelta

from fathom.adapters.cex_spot import CexSpotAdapter
from fathom.strategy.marketdata import Bar, LiveMarketData, MemoryMarketData


def test_memory_closes_drop_open_bar_and_respect_limit():
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    bars = []
    for i in range(5):
        bars.append(
            Bar(
                open_time=t0 + timedelta(hours=i),
                close_time=t0 + timedelta(hours=i + 1),
                close=float(i + 1),
            )
        )
    data = MemoryMarketData(bars={("BTCUSDT", "1h"): bars})
    # now is inside the last bar, so close 5 is still forming
    now = t0 + timedelta(hours=4, minutes=30)
    assert data.closes("BTCUSDT", "1h", limit=10, now=now) == [1.0, 2.0, 3.0, 4.0]
    assert data.closes("BTCUSDT", "1h", limit=2, now=t0 + timedelta(hours=5)) == [4.0, 5.0]


def _kline(open_ms: int, close: float, interval_ms: int) -> list:
    return [open_ms, close, close, close, close, 1, open_ms + interval_ms - 1]


def test_live_closes_drop_forming_binance_candle():
    interval_ms = 3_600_000
    start = datetime(2026, 6, 1, tzinfo=UTC)
    start_ms = int(start.timestamp() * 1000)
    rows = [_kline(start_ms + i * interval_ms, float(i + 1), interval_ms) for i in range(4)]
    adapter = CexSpotAdapter(klines_by_symbol={"BTCUSDT": rows}, symbols=["BTCUSDT"])
    data = LiveMarketData(cex=adapter)
    # third bar has closed; fourth (index 3) closes at start+4h
    now = start + timedelta(hours=3, minutes=10)
    assert data.closes("BTCUSDT", "1h", limit=10, now=now) == [1.0, 2.0, 3.0]
