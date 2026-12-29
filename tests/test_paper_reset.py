from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from fathom.exec.market_rules import MarketRules
from fathom.exec.paper_reset import ensure_paper_epoch, first_trade_after

BTC = MarketRules(
    step=Decimal("0.00001"), min_qty=Decimal("0.00001"), min_notional=Decimal("5")
)


class _Result:
    def __init__(self, row):
        self._row = row

    def fetchone(self):
        return self._row


class _Conn:
    def __init__(self, started):
        self.started = started
        self.baseline = None

    def execute(self, sql, params=None):
        if "SELECT started_at" in sql:
            return _Result({"started_at": self.started})
        if "UPDATE exec_orders" in sql:
            return _Result(None)
        if "UPDATE exec_paper_epochs" in sql:
            self.started = params[0]
            self.baseline = params[1]
            return _Result(None)
        raise AssertionError(sql)

    def commit(self):
        return None


class _Store:
    def __init__(self, positions):
        self.positions = positions

    def list_exec_positions(self, conn, strategy, mode):
        return list(self.positions)


class _Engine:
    def __init__(self, conn, positions):
        self.conn = conn
        self.store = _Store(positions)
        self.sold = []

    def process_signal(self, signal, force_mode=None):
        self.sold.append(signal.qty)
        for pos in self.store.positions:
            if pos["symbol_or_market"] == signal.symbol_or_market:
                # Exchange step leaves unsellable dust.
                pos["qty"] = 0.000004
        return {"status": "filled", "order_id": 1}


def test_first_trade_waits_for_the_next_utc_open():
    now = datetime(2026, 12, 29, 2, 30, tzinfo=UTC)
    assert first_trade_after(now) == datetime(2026, 12, 30, 0, 1, tzinfo=UTC)


def test_reset_treats_dust_as_flat_and_defers_the_first_trade(monkeypatch):
    monkeypatch.setattr("fathom.exec.paper_reset.rules_for", lambda symbol: BTC)
    conn = _Conn(None)
    engine = _Engine(
        conn,
        [
            {
                "symbol_or_market": "BTCUSDT",
                "qty": 0.002,
                "avg_price": 90000.0,
                "realized_pnl_usd": 1.5,
            }
        ],
    )
    now = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
    result = ensure_paper_epoch(engine, "crypto_tsmom_daily", now=now)
    assert result["ok"] is True
    assert result["reset"] is True
    assert engine.sold == [0.002]
    assert conn.started == datetime(2026, 12, 30, 0, 1, tzinfo=UTC)

    waiting = ensure_paper_epoch(engine, "crypto_tsmom_daily", now=now)
    assert waiting == {"ok": True, "deferred": True}
