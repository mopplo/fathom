from datetime import UTC, datetime
from decimal import Decimal

import pytest

from fathom.exec.market_rules import MarketRules
from fathom.exec.strategies.tsmom import CryptoTsmomStrategy, blend_components

BTC = MarketRules(step=Decimal("0.00001"), min_qty=Decimal("0.00001"), min_notional=Decimal("5"))


def _path(up: bool) -> list[float]:
    price = [50_000.0]
    for i in range(69):
        price.append(price[-1] * (1 + (0.004 if up else -0.004) + (0.03 if i % 2 else -0.03)))
    return price


def test_dust_left_after_sell_does_not_block_the_next_buy():
    strategy = CryptoTsmomStrategy(["BTCUSDT"], lookbacks=[20, 30, 60], vol_target=0.01)
    now = datetime(2026, 12, 29, tzinfo=UTC)
    held = 0.0
    components: dict[str, float] = {}

    buy = strategy.signal(
        "BTCUSDT",
        _path(True),
        {"qty": held, "trend_components": components},
        sleeve_usd=100,
        now=now,
        rules=BTC,
    )
    assert buy is not None and buy.side == "buy"
    sent = BTC.floor_qty(buy.qty)
    held = sent * 0.999
    components = blend_components(buy.meta["trend_before"], buy.meta["trend_target"], held)

    sell = strategy.signal(
        "BTCUSDT",
        _path(False),
        {"qty": held, "trend_components": components},
        sleeve_usd=100,
        now=now,
        rules=BTC,
    )
    assert sell is not None and sell.side == "sell"
    sold = BTC.floor_qty(sell.qty)
    held = held - sold
    assert held > 0
    assert not BTC.tradable(held, sell.price)
    components = blend_components(sell.meta["trend_before"], sell.meta["trend_target"], held)

    again = strategy.signal(
        "BTCUSDT",
        _path(True),
        {"qty": held, "trend_components": components},
        sleeve_usd=100,
        now=now,
        rules=BTC,
    )
    assert again is not None and again.side == "buy"


def _direction_path(*, short_up: bool, long_up: bool) -> list[float]:
    """20-day and 30/60-day momentum point the requested way, with stable volatility."""
    closes = [100.0]
    for i in range(69):
        drift = 0.004 if long_up else -0.004
        closes.append(closes[-1] * (1 + drift + (0.02 if i % 2 else -0.02)))
    # The last 20 bars override the short lookback without changing the long ones.
    pivot = closes[-21]
    for step in range(1, 21):
        closes[-21 + step] = pivot * (1.002 if short_up else 0.998) ** step
    return closes


def test_exited_component_dust_does_not_block_its_rebuy():
    strategy = CryptoTsmomStrategy(["BTCUSDT"], lookbacks=[20, 30, 60], vol_target=0.01)
    now = datetime(2026, 12, 29, tzinfo=UTC)
    entry = strategy.signal(
        "BTCUSDT",
        _direction_path(short_up=True, long_up=True),
        None,
        sleeve_usd=100,
        now=now,
        rules=BTC,
    )
    assert entry is not None and entry.side == "buy"
    held = BTC.floor_qty(entry.qty) * 0.999
    components = blend_components(entry.meta["trend_before"], entry.meta["trend_target"], held)
    assert all(value > 0 for value in components.values())

    exit_short = strategy.signal(
        "BTCUSDT",
        _direction_path(short_up=False, long_up=True),
        {"qty": held, "trend_components": components},
        sleeve_usd=100,
        now=now,
        rules=BTC,
    )
    assert exit_short is not None and exit_short.side == "sell"
    # The sell fills a hair short of the requested size, as fees and rounding do.
    held -= exit_short.qty * 0.999
    components = blend_components(
        exit_short.meta["trend_before"], exit_short.meta["trend_target"], held
    )

    rebuy = strategy.signal(
        "BTCUSDT",
        _direction_path(short_up=True, long_up=True),
        {"qty": held, "trend_components": components},
        sleeve_usd=100,
        now=now,
        rules=BTC,
    )
    assert rebuy is not None and rebuy.side == "buy"


def test_one_component_exit_and_another_entry_keep_their_own_state():
    before = {"20": 0.0, "30": 0.03}
    target = {"20": 0.03, "30": 0.0}
    blended = blend_components(before, target, 0.02997, rules=BTC, price=90_000.0)
    assert blended["30"] == 0.0
    assert blended["20"] == pytest.approx(0.02997)


def test_genuine_partial_fill_still_blends_proportionally():
    before = {"20": 0.0, "30": 0.0}
    target = {"20": 0.04, "30": 0.04}
    blended = blend_components(before, target, 0.04)
    assert blended["20"] == pytest.approx(0.02)
    assert blended["30"] == pytest.approx(0.02)


def test_partial_sell_below_minimum_is_not_sent():
    strategy = CryptoTsmomStrategy(["BTCUSDT"], lookbacks=[20, 30], vol_target=1.0)
    # 20-day flips down, 30-day stays up, so only half the position is sold.
    closes = [100.0] * 40
    closes[-21] = 120.0
    closes[-1] = 110.0
    signal = strategy.signal(
        "BTCUSDT",
        closes,
        {"qty": 0.08, "trend_components": {"20": 0.04, "30": 0.04}},
        sleeve_usd=100,
        now=datetime(2026, 12, 29, tzinfo=UTC),
        rules=BTC,
    )
    assert signal is None
