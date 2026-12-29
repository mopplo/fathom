from datetime import UTC, datetime
from decimal import Decimal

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
