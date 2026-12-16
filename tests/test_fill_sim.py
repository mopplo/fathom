from fathom.exec.fill_sim import BookLevel, simulate_fill
from fathom.exec.order_manager import order_from_target
from fathom.portfolio.sizer import TargetPosition


def test_no_book_uses_fixed_slippage():
    sim = simulate_fill(
        side="buy",
        qty=2,
        limit_price=100,
        fee_rate=0.0,
        slippage_bps=100,
    )
    assert sim.fill_model == "fixed"
    assert sim.status == "filled"
    assert sim.price == 101
    assert sim.qty == 2


def test_buy_walks_asks_and_partials_when_depth_runs_out():
    sim = simulate_fill(
        side="buy",
        qty=5,
        limit_price=12,
        fee_rate=0.0,
        slippage_bps=0,
        asks=[BookLevel(10, 2), BookLevel(11, 2), BookLevel(13, 10)],
    )
    assert sim.fill_model == "book"
    assert sim.status == "partial"
    assert sim.qty == 4
    assert sim.price == (10 * 2 + 11 * 2) / 4


def test_sell_walks_bids_down():
    sim = simulate_fill(
        side="sell",
        qty=3,
        limit_price=9,
        fee_rate=0.0,
        slippage_bps=0,
        bids=[BookLevel(10, 1), BookLevel(9, 2), BookLevel(8, 5)],
    )
    assert sim.status == "filled"
    assert sim.qty == 3
    assert sim.price == (10 * 1 + 9 * 2) / 3


def test_order_from_target_buys_the_gap_and_skips_flat_delta():
    target = TargetPosition(
        "binance:BTCUSDT", qty=1.5, limit_price=100, reason="weight", event_key="BTCUSDT"
    )
    buy = order_from_target(
        target,
        0.5,
        strategy="cex_ma_paper",
        lane="CRYPTO",
        venue="cex_spot",
        symbol="BTCUSDT",
        mode="paper",
        signal_key="k",
    )
    assert buy is not None
    assert buy.side == "buy"
    assert buy.qty == 1
    assert buy.meta["event_key"] == "BTCUSDT"
    assert (
        order_from_target(
            target,
            1.5,
            strategy="cex_ma_paper",
            lane="CRYPTO",
            venue="cex_spot",
            symbol="BTCUSDT",
            mode="paper",
            signal_key="k2",
        )
        is None
    )
