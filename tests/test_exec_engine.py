from __future__ import annotations

import pytest

from exec_fakes import FakeConn, FakeRepos
from fathom.core.config import Settings
from fathom.exec.adapters.paper import PaperAdapter
from fathom.exec.engine import ExecutionEngine
from fathom.exec.types import Signal


def _signal(**kwargs) -> Signal:
    base = dict(
        strategy="cex_ma_paper",
        lane="CRYPTO",
        venue="cex_spot",
        symbol_or_market="BTCUSDT",
        target="long",
        side="buy",
        price=100.0,
        qty=0.5,
        notional_usd=50.0,
        signal_key="cex_ma:BTCUSDT:long:60:100.0000",
        quote_age_s=0.0,
        meta={},
    )
    base.update(kwargs)
    return Signal(**base)  # type: ignore[arg-type]


def _engine(monkeypatch, fake: FakeRepos, conn: FakeConn | None = None) -> ExecutionEngine:
    del monkeypatch
    settings = Settings.model_validate({})
    return ExecutionEngine(conn or FakeConn(), settings, paper=PaperAdapter(settings), store=fake)


def test_mode_off_ignores_force_paper(monkeypatch):
    fake = FakeRepos()
    fake.controls["cex_ma_paper"] = {
        "strategy": "cex_ma_paper",
        "lane": "CRYPTO",
        "mode": "off",
        "halted": False,
        "halt_reason": "",
        "daily_loss_limit_usd": 5.0,
        "max_order_usd": 50.0,
        "max_open_positions": 3,
        "bankroll_usd": 100.0,
        "symbol_whitelist": "BTCUSDT,ETHUSDT",
        "cooldown_seconds": 0,
    }
    engine = _engine(monkeypatch, fake)
    result = engine.process_signal(_signal(), force_mode="paper")
    assert result["status"] == "skipped"
    assert result["reason"] == "mode_off"
    assert fake.orders == []


def test_buy_records_fee_as_realized_not_notional(monkeypatch):
    fake = FakeRepos()
    fake.controls["cex_ma_paper"] = {
        "strategy": "cex_ma_paper",
        "lane": "CRYPTO",
        "mode": "paper",
        "halted": False,
        "halt_reason": "",
        "daily_loss_limit_usd": 5.0,
        "max_order_usd": 50.0,
        "max_open_positions": 3,
        "bankroll_usd": 100.0,
        "symbol_whitelist": "BTCUSDT,ETHUSDT",
        "cooldown_seconds": 0,
    }
    engine = _engine(monkeypatch, fake)
    result = engine.process_signal(_signal(notional_usd=50.0, qty=0.5, price=100.0))
    assert result["status"] == "filled"
    pnl = fake.today_exec_pnl(None, "cex_ma_paper", "paper")
    assert pnl == pytest.approx(fake.fills[0]["realized_pnl_usd"])
    assert pnl > -1.0  # fee only, not -50 notional
    assert pnl < 0.0

    # Same-day sell must not be blocked by daily_loss_limit after a buy.
    pos = fake.positions[("cex_ma_paper", "BTCUSDT", "paper")]
    avg = float(pos["avg_price"])
    sell = _signal(
        target="flat",
        side="sell",
        qty=pos["qty"],
        notional_usd=50.0,
        signal_key="cex_ma:BTCUSDT:flat:60:110.0000",
        price=110.0,
    )
    sell_result = engine.process_signal(sell)
    assert sell_result["status"] == "filled"
    assert not fake.controls["cex_ma_paper"]["halted"]
    sell_fill = fake.fills[-1]
    qty = sell_fill["qty"]
    # Paper sell worsens price by slippage; engine uses fill price vs prior avg.
    assert sell_fill["realized_pnl_usd"] == pytest.approx(
        (sell_fill["price"] - avg) * qty - sell_fill["fee_usd"], rel=1e-6
    )


class _BoomAdapter:
    def place(self, _intent):
        raise RuntimeError("venue down")


def test_pending_committed_before_venue_failure(monkeypatch):
    fake = FakeRepos()
    fake.controls["cex_ma_paper"] = {
        "strategy": "cex_ma_paper",
        "lane": "CRYPTO",
        "mode": "paper",
        "halted": False,
        "halt_reason": "",
        "daily_loss_limit_usd": 5.0,
        "max_order_usd": 50.0,
        "max_open_positions": 3,
        "bankroll_usd": 100.0,
        "symbol_whitelist": "BTCUSDT,ETHUSDT",
        "cooldown_seconds": 0,
    }
    conn = FakeConn()
    settings = Settings.model_validate({})
    engine = ExecutionEngine(conn, settings, paper=_BoomAdapter(), store=fake)  # type: ignore[arg-type]
    with pytest.raises(RuntimeError, match="venue down"):
        engine.process_signal(_signal())
    assert conn.commits >= 1
    assert fake.orders[0]["status"] == "pending"


def test_paper_open_loss_does_not_block_buys(monkeypatch):
    fake = FakeRepos()
    fake.controls["cex_ma_paper"] = {
        "strategy": "cex_ma_paper",
        "lane": "CRYPTO",
        "mode": "paper",
        "halted": False,
        "halt_reason": "",
        "daily_loss_limit_usd": 5.0,
        "max_order_usd": 50.0,
        "max_open_positions": 3,
        "bankroll_usd": 100.0,
        "symbol_whitelist": "BTCUSDT,ETHUSDT",
        "cooldown_seconds": 0,
    }
    fake.positions[("cex_ma_paper", "ETHUSDT", "paper")] = {
        "strategy": "cex_ma_paper",
        "lane": "CRYPTO",
        "symbol_or_market": "ETHUSDT",
        "mode": "paper",
        "side": "long",
        "qty": 1.0,
        "avg_price": 100.0,
        "realized_pnl_usd": 0.0,
    }
    engine = _engine(monkeypatch, fake)
    result = engine.process_signal(
        _signal(meta={"marks": {"ETHUSDT": 90}}, signal_key="cex_ma:BTCUSDT:long:2")
    )
    assert result["status"] != "rejected"
    assert not fake.controls["cex_ma_paper"]["halted"]


def test_book_partial_fill_updates_position_with_filled_qty(monkeypatch):
    fake = FakeRepos()
    fake.controls["cex_ma_paper"] = {
        "strategy": "cex_ma_paper",
        "lane": "CRYPTO",
        "mode": "paper",
        "halted": False,
        "halt_reason": "",
        "daily_loss_limit_usd": 5.0,
        "max_order_usd": 50.0,
        "max_open_positions": 3,
        "bankroll_usd": 100.0,
        "symbol_whitelist": "BTCUSDT,ETHUSDT",
        "cooldown_seconds": 0,
    }
    engine = _engine(monkeypatch, fake)
    result = engine.process_signal(
        _signal(
            qty=2,
            price=100,
            notional_usd=50,
            meta={"book": {"asks": [[100, 0.4]], "bids": [[99, 1]]}},
        )
    )
    assert result["status"] == "partial"
    assert result["fill_model"] == "book"
    assert result["qty"] == pytest.approx(0.4 * (1 - 0.001))
    pos = fake.positions[("cex_ma_paper", "BTCUSDT", "paper")]
    assert pos["qty"] == pytest.approx(0.4 * (1 - 0.001))
    assert fake.orders[-1]["status"] == "partial"
    assert fake.orders[-1]["quote_snapshot"]["model"] == "book"


def test_rejected_exit_is_recorded_once_and_can_retry_same_signal(monkeypatch):
    fake = FakeRepos()
    fake.controls["cex_ma_paper"] = {
        "strategy": "cex_ma_paper",
        "lane": "CRYPTO",
        "mode": "paper",
        "halted": False,
        "halt_reason": "",
        "daily_loss_limit_usd": 5.0,
        "max_order_usd": 50.0,
        "max_open_positions": 3,
        "bankroll_usd": 100.0,
        "symbol_whitelist": "BTCUSDT,ETHUSDT",
        "cooldown_seconds": 0,
    }
    engine = _engine(monkeypatch, fake)
    assert engine.process_signal(_signal())["status"] == "filled"
    qty = fake.positions[("cex_ma_paper", "BTCUSDT", "paper")]["qty"]
    sell = dict(target="flat", side="sell", qty=qty, notional_usd=qty * 120, price=120.0,
                signal_key="exit-1")
    first = engine.process_signal(_signal(**sell, quote_age_s=60))
    second = engine.process_signal(_signal(**sell, quote_age_s=60))
    assert first["status"] == second["status"] == "rejected"
    assert len([o for o in fake.orders if o["side"] == "sell"]) == 1

    final = engine.process_signal(_signal(**sell))
    assert final["status"] == "filled"
    assert fake.positions[("cex_ma_paper", "BTCUSDT", "paper")]["qty"] == pytest.approx(0)
