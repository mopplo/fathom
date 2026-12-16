from datetime import UTC, datetime, timedelta

from fathom.backtest.report import probability_scores
from fathom.backtest.runner import run_backtest
from fathom.exec.strategies.cex_ma import CexMaStrategy
from fathom.strategy.marketdata import Bar
from fathom.strategy.replay import ReplayMarketData


def _daily(closes: list[float], start: datetime) -> list[Bar]:
    bars = []
    for i, close in enumerate(closes):
        open_time = start + timedelta(days=i)
        bars.append(
            Bar(
                open_time=open_time,
                close_time=open_time + timedelta(days=1),
                close=close,
            )
        )
    return bars


def test_replay_hides_future_quotes_and_bars():
    start = datetime(2024, 1, 1, tzinfo=UTC)
    from fathom.strategy.marketdata import Quote

    future = start + timedelta(days=3)
    data = ReplayMarketData(
        bars={("BTCUSDT", "1d"): _daily([1, 2, 3, 4], start)},
        quotes={"binance:BTCUSDT": Quote("binance:BTCUSDT", 1, 2, 1.5, future)},
    )
    data.set_now(start + timedelta(days=2))
    assert data.closes("BTCUSDT", "1d", 10, start + timedelta(days=2)) == [1, 2]
    assert data.quote("binance:BTCUSDT") is None


def test_cex_ma_backtest_matches_hand_calc():
    """fast=2 slow=5. Cross up on the first 20, cross down on the 5.

    Sleeve is 100, slippage and fees are zero, so the buy is 5 units at 20
    and the sell is those 5 units at 5. PnL is (5-20)*5 = -75.
    """
    start = datetime(2024, 1, 1, tzinfo=UTC)
    closes = [10, 10, 10, 10, 10, 20, 20, 20, 5]
    data = ReplayMarketData(bars={("BTCUSDT", "1d"): _daily(closes, start)})
    strategy = CexMaStrategy(["BTCUSDT"], fast=2, slow=5, interval="1d")
    result = run_backtest(
        strategy,
        data,
        start=start + timedelta(days=1),
        end=start + timedelta(days=len(closes)),
        step=timedelta(days=1),
        symbols=["BTCUSDT"],
        interval="1d",
        bankroll_usd=100,
        fee_rate=0,
        slippage_bps=0,
    )
    assert [(f.side, f.qty, f.price) for f in result.fills] == [
        ("buy", 5.0, 20.0),
        ("sell", 5.0, 5.0),
    ]
    assert result.report is not None
    assert result.report.pnl == -75
    assert result.report.trades == 2
    assert result.report.win_rate == 0


def test_probability_scores():
    brier, log_loss = probability_scores([(0.8, 1), (0.2, 0)])
    assert brier is not None and brier < 0.1
    assert log_loss is not None and log_loss > 0
