from datetime import UTC, datetime, timedelta

from fathom.backtest.runner import run_backtest
from fathom.exec.strategies.funding_carry import FundingCarryStrategy, carry_on
from fathom.exec.strategies.struct_arb import PredStructArbStrategy, basket_side, neg_risk_events
from fathom.exec.strategies.tsmom import CryptoTsmomStrategy, momentum_direction
from fathom.strategy.context import DictFeatures, EmptyFeatures, StrategyContext
from fathom.strategy.marketdata import Bar, MemoryMarketData
from fathom.strategy.replay import ReplayMarketData


def test_basket_buys_when_asks_sum_below_one():
    assert basket_side([0.4, 0.4], [0.39, 0.39], cost=0.02) == "buy"
    assert basket_side([0.6, 0.6], [0.55, 0.55], cost=0.02) == "sell"
    assert basket_side([0.5, 0.5], [0.49, 0.49], cost=0.02) is None


def test_struct_arb_emits_one_view_per_leg():
    ctx = StrategyContext(
        now=datetime(2026, 1, 1, tzinfo=UTC),
        data=MemoryMarketData(),
        positions={},
        features=DictFeatures(
            {
                "neg_risk_events": neg_risk_events(
                    [
                        {
                            "id": "ev1",
                            "negRisk": True,
                            "markets": [
                                {"conditionId": "a", "bestAsk": 0.4, "bestBid": 0.39},
                                {"conditionId": "b", "bestAsk": 0.4, "bestBid": 0.39},
                            ],
                        }
                    ]
                )
            }
        ),
    )
    views = PredStructArbStrategy(cost=0.02).on_tick(ctx)
    assert len(views) == 2
    assert {v.meta["symbol"] for v in views} == {"a", "b"}
    assert views[0].event_key == "ev1"
    assert views[0].meta["side"] == "buy"


def test_tsmom_backtest_buys_a_rising_market_and_skips_a_falling_one():
    start = datetime(2024, 1, 1, tzinfo=UTC)
    rising = [100 + i for i in range(40)]
    falling = [100 - i for i in range(40)]
    bars = {}
    for symbol, closes in (("BTCUSDT", rising), ("ETHUSDT", falling)):
        series = []
        for i, close in enumerate(closes):
            open_time = start + timedelta(days=i)
            series.append(
                Bar(open_time, open_time + timedelta(days=1), float(close), open=float(close))
            )
        bars[(symbol, "1d")] = series
    strategy = CryptoTsmomStrategy(["BTCUSDT", "ETHUSDT"], lookback=20, vol_window=10)
    result = run_backtest(
        strategy,
        ReplayMarketData(bars=bars),
        start=start + timedelta(days=1),
        end=start + timedelta(days=len(rising)),
        step=timedelta(days=1),
        symbols=["BTCUSDT", "ETHUSDT"],
        interval="1d",
        bankroll_usd=100,
    )
    bought = {fill.symbol for fill in result.fills if fill.side == "buy"}
    assert "BTCUSDT" in bought
    assert "ETHUSDT" not in bought
    assert momentum_direction(falling, 20) == 0.0


def test_funding_carry_is_an_alert_not_an_order():
    assert carry_on(0.0002, 0.0001)
    assert not carry_on(0.0, 0.0001)
    ctx = StrategyContext(
        now=datetime(2026, 1, 1, tzinfo=UTC),
        data=MemoryMarketData(),
        positions={},
        features=DictFeatures({"funding_rates": [{"symbol": "BTCUSDT", "rate": 0.0004}]}),
    )
    views = FundingCarryStrategy(["BTCUSDT"], threshold=0.0001).on_tick(ctx)
    assert len(views) == 1
    assert views[0].kind == "alert"
    assert views[0].meta["record_only"] is True
    assert views[0].meta["legs"] == "spot_long_perp_short"


def test_empty_features_do_not_trade():
    ctx = StrategyContext(
        now=datetime(2026, 1, 1, tzinfo=UTC),
        data=MemoryMarketData(),
        positions={},
        features=EmptyFeatures(),
    )
    assert PredStructArbStrategy().on_tick(ctx) == []
    assert FundingCarryStrategy(["BTCUSDT"]).on_tick(ctx) == []
