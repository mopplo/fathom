import dataclasses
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


def test_replay_closes_handles_unsorted_bars_and_limits():
    start = datetime(2024, 1, 1, tzinfo=UTC)
    bars = _daily([1, 2, 3, 4, 5], start)
    data = ReplayMarketData(bars={("BTCUSDT", "1d"): list(reversed(bars))})
    day = timedelta(days=1)
    assert data.closes("BTCUSDT", "1d", 2, start + 3 * day) == [2, 3]
    assert data.closes("BTCUSDT", "1d", 10, start + 3 * day - timedelta(seconds=1)) == [1, 2]
    assert data.closes("BTCUSDT", "1d", 10, start) == []
    assert data.closes("BTCUSDT", "1d", 3, start + 10 * day) == [3, 4, 5]
    assert data.closes("ETHUSDT", "1d", 3, start + 10 * day) == []


def test_replay_closes_is_fast_on_long_hourly_history():
    import time

    start = datetime(2024, 1, 1, tzinfo=UTC)
    bars = [
        Bar(
            open_time=start + timedelta(hours=i),
            close_time=start + timedelta(hours=i + 1),
            close=float(i),
        )
        for i in range(20_000)
    ]
    data = ReplayMarketData(bars={("BTCUSDT", "1h"): bars})
    began = time.perf_counter()
    for i in range(0, 20_000, 2):
        data.closes("BTCUSDT", "1h", 55, start + timedelta(hours=i))
    assert time.perf_counter() - began < 1.0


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


def test_multi_symbol_backtest_sums_realized_pnl_across_symbols():
    from fathom.portfolio.sizer import SizerConfig

    start = datetime(2024, 1, 1, tzinfo=UTC)
    closes = [10, 10, 10, 10, 10, 20, 20, 20, 5]
    data = ReplayMarketData(
        bars={
            ("BTCUSDT", "1d"): _daily(closes, start),
            ("ETHUSDT", "1d"): _daily(closes, start),
        }
    )
    strategy = CexMaStrategy(["BTCUSDT", "ETHUSDT"], fast=2, slow=5, interval="1d")
    result = run_backtest(
        strategy,
        data,
        start=start + timedelta(days=1),
        end=start + timedelta(days=len(closes)),
        step=timedelta(days=1),
        symbols=["BTCUSDT", "ETHUSDT"],
        interval="1d",
        bankroll_usd=200,
        sizer=SizerConfig(sleeve_usd=100, bankroll_usd=200),
    )
    assert result.report is not None
    assert result.report.trades == 4
    assert result.report.pnl == -150
    assert result.equity[-1] == 50


def test_probability_scores():
    brier, log_loss = probability_scores([(0.8, 1), (0.2, 0)])
    assert brier is not None and brier < 0.1
    assert log_loss is not None and log_loss > 0


def test_backtest_reports_buy_and_hold_benchmark_and_excess_pnl():
    import pytest

    start = datetime(2024, 1, 1, tzinfo=UTC)
    # First bar close is 10, peaks at 20, ends at 5 -> buy & hold loses -50% (-$50 on $100)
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
    )
    assert result.report is not None
    assert result.report.benchmark_pnl == pytest.approx(-50.0)
    assert result.report.excess_pnl == pytest.approx(-25.0)
    assert result.report.benchmark_max_drawdown == pytest.approx(0.75)
    d = result.report.as_dict()
    assert d["benchmark_pnl"] == pytest.approx(-50.0)
    assert d["excess_pnl"] == pytest.approx(-25.0)


def test_backtest_cli_supports_crypto_tsmom_daily(monkeypatch):
    from fathom.backtest import cli

    saved_runs: list[dict] = []
    start = datetime(2024, 1, 1, tzinfo=UTC)
    fake_rows = [
        {
            "open_time": start + timedelta(days=i),
            "close_time": start + timedelta(days=i + 1),
            "close": 100.0 + i * 2.0,
            "open": 100.0 + i * 2.0,
        }
        for i in range(80)
    ]

    class FakeCtx:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def commit(self):
            pass

    monkeypatch.setattr(cli, "connection", lambda _s: FakeCtx())
    monkeypatch.setattr(cli.repos, "load_kline_history", lambda *_a, **_k: fake_rows)
    monkeypatch.setattr(
        cli.repos,
        "insert_backtest_run",
        lambda _c, **kw: saved_runs.append(kw) or 1,
    )

    import pytest

    with pytest.raises(SystemExit) as exc:
        cli.main(
            [
                "--strategy",
                "crypto_tsmom_daily",
                "--symbol",
                "BTCUSDT",
                "--from",
                "2024-01-02",
                "--to",
                "2024-03-21",
                "--interval",
                "1d",
            ]
        )
    assert exc.value.code == 0
    assert len(saved_runs) == 1
    assert saved_runs[0]["strategy"] == "crypto_tsmom_daily"
    assert saved_runs[0]["report"]["pnl"] > 0
    assert "benchmark_pnl" in saved_runs[0]["report"]
    assert "excess_pnl" in saved_runs[0]["report"]


def _patch_cli(monkeypatch, rows_by_key: dict, saved_runs: list[dict], loads: list[tuple]):
    from fathom.backtest import cli

    class FakeCtx:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def commit(self):
            pass

    def load(_conn, *, instrument, interval, start, end):
        loads.append((instrument, interval))
        return rows_by_key.get((instrument, interval), [])

    monkeypatch.setattr(cli, "connection", lambda _s: FakeCtx())
    monkeypatch.setattr(cli.repos, "load_kline_history", load)
    monkeypatch.setattr(
        cli.repos,
        "insert_backtest_run",
        lambda _c, **kw: saved_runs.append(kw) or 1,
    )
    return cli


def _hourly_rows(closes: list[float], start: datetime) -> list[dict]:
    return [
        {
            "open_time": start + timedelta(hours=i),
            "close_time": start + timedelta(hours=i + 1),
            "close": close,
        }
        for i, close in enumerate(closes)
    ]


def test_backtest_cli_runs_all_symbols_with_one_sleeve_each(monkeypatch):
    import pytest

    start = datetime(2024, 1, 1, tzinfo=UTC)
    flat = [100.0] * 80
    rows = {
        ("BTCUSDT", "1h"): _hourly_rows(flat[:-1] + [200.0], start),
        ("ETHUSDT", "1h"): _hourly_rows(flat, start),
    }
    saved: list[dict] = []
    loads: list[tuple] = []
    cli = _patch_cli(monkeypatch, rows, saved, loads)

    with pytest.raises(SystemExit) as exc:
        cli.main(
            [
                "--strategy",
                "cex_ma",
                "--symbol",
                "BTCUSDT,ETHUSDT",
                "--from",
                "2024-01-01T01:00:00",
                "--to",
                "2024-01-04T08:00:00",
            ]
        )
    assert exc.value.code == 0
    assert sorted(loads) == [("BTCUSDT", "1h"), ("ETHUSDT", "1h")]
    assert len(saved) == 1
    run = saved[0]
    assert run["strategy"] == "cex_ma_paper"
    assert run["params"]["symbols"] == ["BTCUSDT", "ETHUSDT"]
    assert run["params"]["interval"] == "1h"
    sleeve = run["params"]["sleeve_usd"]
    assert run["params"]["bankroll_usd"] == pytest.approx(sleeve * 2)
    fee = cli.get_settings().paper_fee_rate
    # BTC doubles, ETH is flat: 2*sleeve + sleeve after entry fees, minus 2*sleeve bankroll.
    assert run["report"]["benchmark_pnl"] == pytest.approx(3 * sleeve * (1 - fee) - 2 * sleeve)


def test_backtest_cli_reads_tsmom_lookback_from_config(monkeypatch):
    from fathom.backtest import cli
    from fathom.strategy.registry import find_spec

    spec = find_spec("crypto_tsmom_daily")
    assert spec is not None
    patched = dataclasses.replace(spec, params={**spec.params, "lookbacks": [30]})
    monkeypatch.setattr(cli, "find_spec", lambda _name: patched)
    strategy = cli._build_strategy("crypto_tsmom_daily", ["BTCUSDT"], "1d", cli.get_settings())
    assert strategy.lookback == 30

