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


def test_validation_reports_drawdown_against_starting_capital():
    from fathom.backtest.trend import capital_drawdown, stop_hit_rate

    equity = [200.0, 260.0, 180.0]
    assert capital_drawdown(equity, 200.0) == 0.1
    # A 20% loss from the starting capital is 160.
    assert stop_hit_rate([200.0, 190.0, 150.0], bankroll=200.0, stop=0.20, horizon=2) == 1.0


def test_trade_count_stays_stable_as_costs_rise():
    start = datetime(2024, 1, 1, tzinfo=UTC)
    closes = [100.0]
    for i in range(220):
        wave = 0.012 if (i // 15) % 2 == 0 else -0.010
        closes.append(closes[-1] * (1 + wave + (0.01 if i % 2 else -0.01)))
    bars = [
        Bar(start + timedelta(days=i), start + timedelta(days=i + 1), price, open=price)
        for i, price in enumerate(closes)
    ]
    strategy = CryptoTsmomStrategy(["BTCUSDT"], lookbacks=[20, 30, 60], vol_target=0.05)
    counts = []
    for cost in (0.0, 3.0):
        result = run_trend_backtest(
            strategy,
            {"BTCUSDT": bars},
            start=start,
            end=start + timedelta(days=len(bars)),
            symbols=["BTCUSDT"],
            bankroll_usd=10_000,
            sleeve_usd=10_000,
            fee_rate=0.001 * cost,
            slippage_bps=5.0 * cost,
        )
        counts.append(len(result.fills))
    assert counts[0] > 4
    assert abs(counts[1] - counts[0]) <= max(2, counts[0] * 0.15)


def test_backtest_skips_buys_below_the_exchange_minimum():
    start = datetime(2024, 1, 1, tzinfo=UTC)
    closes = [100.0, 101.0, 103.0, 106.0, 110.0, 90.0, 80.0]
    opens = [100.0, 100.0, 102.0, 104.0, 108.0, 111.0, 88.0]
    bars = [
        Bar(start + timedelta(days=i), start + timedelta(days=i + 1), c, open=o)
        for i, (c, o) in enumerate(zip(closes, opens, strict=True))
    ]
    strategy = CryptoTsmomStrategy(["BTCUSDT"], lookback=2, vol_window=2, vol_target=1.0)
    result = run_trend_backtest(
        strategy,
        {"BTCUSDT": bars},
        start=start,
        end=start + timedelta(days=len(bars)),
        symbols=["BTCUSDT"],
        bankroll_usd=4,
        sleeve_usd=4,
        fee_rate=0,
        slippage_bps=0,
    )
    assert result.fills == []

