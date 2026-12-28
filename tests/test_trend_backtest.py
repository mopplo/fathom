from datetime import UTC, datetime, timedelta

import pytest

from fathom.backtest.trend import run_trend_backtest
from fathom.exec.strategies.tsmom import CryptoTsmomStrategy, momentum_direction
from fathom.strategy.marketdata import Bar


def test_momentum_uses_exact_lookback():
    # 3-day return compares index 3 with index 0.
    assert momentum_direction([100, 200, 200, 150], 3) == 1.0
    assert momentum_direction([200, 100, 100, 150], 3) == 0.0
    assert momentum_direction([100, 100, 100], 3) is None


def test_trend_fills_next_open_and_does_not_rebalance():
    start = datetime(2024, 1, 1, tzinfo=UTC)
    closes = [100.0, 101.0, 103.0, 106.0, 110.0, 90.0, 80.0]
    opens = [100.0, 100.0, 102.0, 104.0, 108.0, 111.0, 88.0]
    bars = [
        Bar(start + timedelta(days=i), start + timedelta(days=i + 1), c, open=o)
        for i, (c, o) in enumerate(zip(closes, opens, strict=True))
    ]
    strategy = CryptoTsmomStrategy(["BTCUSDT"], lookback=2, vol_window=2, vol_target=1.0)
    r = run_trend_backtest(
        strategy,
        {"BTCUSDT": bars},
        start=start,
        end=start + timedelta(days=len(bars)),
        symbols=["BTCUSDT"],
        bankroll_usd=50,
        sleeve_usd=50,
        fee_rate=0,
        slippage_bps=0,
    )
    assert [(f.side, f.price) for f in r.fills] == [("buy", 104.0), ("sell", 88.0)]
    assert r.fills[0].qty == pytest.approx(r.fills[1].qty)
    assert r.closes == 1
