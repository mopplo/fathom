from datetime import UTC, datetime, timedelta

from fathom.adapters.cex_spot import CexSpotAdapter
from fathom.core.config import Settings
from fathom.exec.strategies.cex_ma import CexMaStrategy, collect_cex_ma_signals
from fathom.strategy.context import EmptyFeatures, StrategyContext
from fathom.strategy.marketdata import Bar, MemoryMarketData


def _bars(closes: list[float], *, start: datetime, hours: int = 1) -> list[Bar]:
    out = []
    for i, close in enumerate(closes):
        open_time = start + timedelta(hours=i * hours)
        out.append(
            Bar(
                open_time=open_time,
                close_time=open_time + timedelta(hours=hours),
                close=close,
            )
        )
    return out


def _ctx(bars: list[Bar], now: datetime) -> StrategyContext:
    return StrategyContext(
        now=now,
        data=MemoryMarketData(bars={("BTCUSDT", "1h"): bars}),
        positions={},
        features=EmptyFeatures(),
    )


def _strategy() -> CexMaStrategy:
    return CexMaStrategy(["BTCUSDT"], fast=2, slow=5, interval="1h")


def test_golden_cross_emits_full_weight():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    closes = [1, 1, 1, 1, 1, 10]
    now = start + timedelta(hours=len(closes))
    views = _strategy().on_tick(_ctx(_bars(closes, start=start), now))
    assert len(views) == 1
    assert views[0].kind == "target_weight"
    assert views[0].value == 1.0
    assert views[0].instrument == "binance:BTCUSDT"
    assert views[0].meta["price"] == 10


def test_death_cross_emits_flat_weight():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    closes = [10, 10, 10, 10, 10, 1]
    now = start + timedelta(hours=len(closes))
    views = _strategy().on_tick(_ctx(_bars(closes, start=start), now))
    assert len(views) == 1
    assert views[0].value == 0.0


def test_no_cross_emits_nothing():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    closes = [1, 1, 1, 1, 1, 1]
    now = start + timedelta(hours=len(closes))
    assert _strategy().on_tick(_ctx(_bars(closes, start=start), now)) == []


def test_open_bar_that_would_cross_is_ignored():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    closes = [1, 1, 1, 1, 1, 1, 10]
    # last bar still open: its close_time is start+7h, now is 30m earlier
    now = start + timedelta(hours=7) - timedelta(minutes=30)
    assert _strategy().on_tick(_ctx(_bars(closes, start=start), now)) == []


def _kline(open_ms: int, close: float) -> list:
    interval = 3_600_000
    return [open_ms, close, close, close, close, 1, open_ms + interval - 1]


def test_collect_shell_no_longer_opens_positions_on_buy_cross():
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    start = now - timedelta(hours=6)
    start_ms = int(start.timestamp() * 1000)
    closes = [1, 1, 1, 1, 1, 10]
    rows = [_kline(start_ms + i * 3_600_000, c) for i, c in enumerate(closes)]
    adapter = CexSpotAdapter(klines_by_symbol={"BTCUSDT": rows}, symbols=["BTCUSDT"])
    settings = Settings(
        PAPER_SYMBOLS="BTCUSDT",
        PAPER_MA_FAST=2,
        PAPER_MA_SLOW=5,
        PAPER_NOTIONAL_USD=50,
    )
    signals = collect_cex_ma_signals(settings=settings, adapter=adapter, positions={})
    assert signals == []


def test_collect_shell_skips_cross_that_is_only_on_the_open_bar():
    now = datetime.now(UTC)
    interval = 3_600_000
    # six flat closed bars, then a forming bar that would cross
    anchor = int((now - timedelta(hours=6)).timestamp() * 1000)
    rows = [_kline(anchor + i * interval, 1) for i in range(6)]
    forming_open = int(now.timestamp() * 1000) - 60_000
    rows.append(_kline(forming_open, 100))
    adapter = CexSpotAdapter(klines_by_symbol={"BTCUSDT": rows}, symbols=["BTCUSDT"])
    settings = Settings(
        PAPER_SYMBOLS="BTCUSDT",
        PAPER_MA_FAST=2,
        PAPER_MA_SLOW=5,
        PAPER_NOTIONAL_USD=50,
    )
    assert collect_cex_ma_signals(settings=settings, adapter=adapter, positions={}) == []


def test_collect_retries_exit_while_trend_remains_down():
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    start = now - timedelta(hours=7)
    start_ms = int(start.timestamp() * 1000)
    closes = [10, 10, 10, 10, 1, 1, 1]
    rows = [_kline(start_ms + i * 3_600_000, c) for i, c in enumerate(closes)]
    adapter = CexSpotAdapter(klines_by_symbol={"BTCUSDT": rows}, symbols=["BTCUSDT"])
    settings = Settings(PAPER_SYMBOLS="BTCUSDT", PAPER_MA_FAST=2, PAPER_MA_SLOW=5)
    held = {"BTCUSDT": {"qty": 2.0}}
    signals = collect_cex_ma_signals(settings=settings, adapter=adapter, positions=held)
    assert len(signals) == 1
    assert signals[0].side == "sell"
    assert signals[0].qty == 2.0
    assert collect_cex_ma_signals(settings=settings, adapter=adapter, positions={}) == []
