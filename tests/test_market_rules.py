from decimal import Decimal

import pytest

from fathom.exec.market_rules import MarketRules, parse_exchange_filters

BTC = MarketRules(step=Decimal("0.00001"), min_qty=Decimal("0.00001"), min_notional=Decimal("5"))


def test_floor_qty_drops_amount_below_one_step():
    assert BTC.floor_qty(0.00025974) == pytest.approx(0.00025)
    assert BTC.floor_qty(0.00000974) == 0.0


def test_untradable_dust_is_not_a_position():
    assert not BTC.tradable(0.00000974, 50_000)
    assert BTC.tradable(0.00011, 50_000)
    assert not BTC.tradable(0.00009, 50_000)


def test_parse_binance_filters():
    rules = parse_exchange_filters(
        [
            {"filterType": "LOT_SIZE", "minQty": "0.00001000", "stepSize": "0.00001000"},
            {"filterType": "NOTIONAL", "minNotional": "5.00000000"},
        ]
    )
    assert rules.step == Decimal("0.00001000")
    assert rules.min_notional == Decimal("5.00000000")
