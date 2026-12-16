from types import SimpleNamespace

import pytest

from fathom.ledger.equity import mark_equity, maybe_halt_on_drawdown
from fathom.ledger.positions import FillLot, derive_positions, unrealized_pnl


def test_derive_weighted_average_and_realized():
    fills = [
        FillLot("cex", "CRYPTO", "BTCUSDT", "paper", "buy", 2, 10, 0.1),
        FillLot("cex", "CRYPTO", "BTCUSDT", "paper", "buy", 2, 12, 0.1),
        FillLot("cex", "CRYPTO", "BTCUSDT", "paper", "sell", 1, 20, 0.1),
    ]
    pos = derive_positions(fills)[("cex", "BTCUSDT", "paper")]
    assert pos.qty == 3
    assert pos.avg_price == 11
    assert pos.realized_pnl_usd == pytest.approx((20 - 11) - 0.3)


def test_unrealized_moves_the_daily_fuse():
    positions = [SimpleNamespace(symbol_or_market="ETHUSDT", qty=1.0, avg_price=100.0)]
    assert unrealized_pnl(positions, {"ETHUSDT": 90.0}) == -10

    calls: list[str] = []

    class Repo:
        def halt_exec_strategy(self, _conn, strategy, reason):
            calls.append(f"{strategy}:{reason}")

    assert maybe_halt_on_drawdown(
        None,
        Repo(),
        strategy="cex_ma_paper",
        today_realized=0,
        unrealized=-10,
        limit_usd=5,
    )
    assert calls == ["cex_ma_paper:drawdown"]


def test_mark_equity_cash_is_bankroll_minus_cost_plus_realized():
    positions = [SimpleNamespace(symbol_or_market="BTCUSDT", qty=2.0, avg_price=10.0)]
    point = mark_equity(positions, {"BTCUSDT": 15.0}, bankroll_usd=100, realized=1)
    assert point.mtm_value == 30
    assert point.unrealized == 10
    assert point.cash == 100 - 20 + 1
    assert point.equity == point.cash + point.mtm_value
