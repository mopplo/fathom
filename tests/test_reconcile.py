from datetime import UTC, datetime

import pytest

from exec_fakes import FakeConn, FakeRepos
from fathom.core.config import Settings
from fathom.exec.reconcile import compare_account, reconcile_live_crypto
from fathom.exec.safety import check_cumulative_loss


def _ledger():
    orders = [{"id": 1, "status": "filled", "symbol_or_market": "BTCUSDT"}]
    fills = [
        {
            "order_id": 1,
            "strategy": "crypto_tsmom_daily",
            "symbol_or_market": "BTCUSDT",
            "side": "buy",
            "qty": 0.0999,
            "venue_order_id": "v1",
            "venue_detail": {
                "gross_qty": 0.1,
                "quote_cost": 10.0,
                "fees": {"BTC": 0.0001},
            },
        }
    ]
    positions = [
        {"strategy": "crypto_tsmom_daily", "symbol_or_market": "BTCUSDT", "qty": 0.0999}
    ]
    trades = {
        "BTCUSDT": [
            {
                "id": "t1",
                "order": "v1",
                "side": "buy",
                "amount": 0.1,
                "price": 100.0,
                "cost": 10.0,
                "fee": {"cost": 0.0001, "currency": "BTC"},
            }
        ]
    }
    return dict(
        baseline={"USDT": 100.0, "BTC": 1.0},
        balances={"USDT": 90.0, "BTC": 1.0999},
        orders=orders,
        fills=fills,
        positions=positions,
        trades=trades,
    )


def test_account_matches_after_base_fee():
    assert compare_account(**_ledger()) == []


@pytest.mark.parametrize(
    "change,kind",
    [
        ("balance", "balance_mismatch"),
        ("position", "position_ledger_mismatch"),
        ("trade", "fill_mismatch"),
    ],
)
def test_account_detects_mismatches(change, kind):
    data = _ledger()
    if change == "balance":
        data["balances"]["USDT"] = 80.0
    elif change == "position":
        data["positions"][0]["qty"] = 0.2
    else:
        data["trades"]["BTCUSDT"] = []
    assert kind in {i["kind"] for i in compare_account(**data)}


class _Cursor:
    def __init__(self, rows=None, row=None):
        self.rows = rows or []
        self.row = row

    def fetchone(self):
        return self.row

    def fetchall(self):
        return self.rows


class _Conn(FakeConn):
    def __init__(self, data):
        super().__init__()
        self.data = data

    def execute(self, sql, params=None):
        if "FROM exec_live_baseline" in sql:
            return _Cursor(
                row={
                    "balances": self.data["baseline"],
                    "created_at": datetime.now(UTC),
                }
            )
        if "FROM exec_orders" in sql:
            return _Cursor(rows=self.data["orders"])
        if "FROM exec_fills" in sql:
            return _Cursor(rows=self.data["fills"])
        if "FROM exec_positions" in sql:
            return _Cursor(rows=self.data["positions"])
        raise AssertionError(sql)


class _Adapter:
    def __init__(self, data):
        self.data = data
        self.settings = Settings.model_validate({"PAPER_SYMBOLS": "BTCUSDT"})

    def fetch_open_orders(self):
        return []

    def fetch_balances(self):
        return self.data["balances"]

    def fetch_trades(self, symbol, since):
        return self.data["trades"].get(symbol, [])


def _setup(monkeypatch):
    data = _ledger()
    fake = FakeRepos()
    fake.upsert_exec_controls(None, strategy="crypto_tsmom_daily", lane="CRYPTO", mode="live")
    fake.unresolved_live_orders = lambda *a: []
    fake.count_exec_orders = lambda *a, **k: 0
    monkeypatch.setattr("fathom.exec.reconcile.repos", fake)
    alerts = []
    monkeypatch.setattr("fathom.exec.safety.alert", lambda _s, text: alerts.append(text))
    return data, fake, alerts


def test_reconcile_halts_and_alerts_once_on_mismatch(monkeypatch):
    data, fake, alerts = _setup(monkeypatch)
    conn = _Conn(data)
    adapter = _Adapter(data)
    assert reconcile_live_crypto(conn, strategy="crypto_tsmom_daily", adapter=adapter).ok
    data["balances"]["BTC"] = 0.0
    for _ in range(2):
        result = reconcile_live_crypto(conn, strategy="crypto_tsmom_daily", adapter=adapter)
        assert not result.ok
        assert result.reason == "account_mismatch"
    assert fake.controls["crypto_tsmom_daily"]["halted"]
    assert len(alerts) == 1


def test_one_fetch_timeout_does_not_halt(monkeypatch):
    data, fake, alerts = _setup(monkeypatch)
    monkeypatch.setattr("fathom.exec.reconcile.time.sleep", lambda _s: None)

    class Flaky(_Adapter):
        def __init__(self, data):
            super().__init__(data)
            self.calls = 0

        def fetch_balances(self):
            self.calls += 1
            if self.calls == 1:
                raise TimeoutError("timeout")
            return self.data["balances"]

    adapter = Flaky(data)
    result = reconcile_live_crypto(_Conn(data), strategy="crypto_tsmom_daily", adapter=adapter)
    assert result.ok
    assert adapter.calls == 2
    assert not fake.controls["crypto_tsmom_daily"].get("halted")
    assert alerts == []


def test_repeated_fetch_failure_pauses_without_halting(monkeypatch):
    data, fake, alerts = _setup(monkeypatch)
    monkeypatch.setattr("fathom.exec.reconcile.time.sleep", lambda _s: None)

    class Down(_Adapter):
        def fetch_balances(self):
            raise TimeoutError("timeout")

    result = reconcile_live_crypto(_Conn(data), strategy="crypto_tsmom_daily", adapter=Down(data))
    assert not result.ok
    assert result.reason == "fetch_failed"
    assert not fake.controls["crypto_tsmom_daily"].get("halted")


def test_reconcile_halts_on_unresolved_order(monkeypatch):
    data, fake, alerts = _setup(monkeypatch)
    monkeypatch.setattr("fathom.exec.reconcile.resolve_unknown_orders", lambda *a, **k: [1])
    result = reconcile_live_crypto(
        _Conn(data), strategy="crypto_tsmom_daily", adapter=_Adapter(data)
    )
    assert not result.ok
    assert result.reason == "unresolved_live_order"
    assert fake.controls["crypto_tsmom_daily"]["halted"]
    assert len(alerts) == 1


def test_cumulative_loss_includes_unrealized_and_ignores_paper(monkeypatch):
    _, fake, alerts = _setup(monkeypatch)
    conn = FakeConn()
    settings = Settings()
    for mode, qty in (("paper", 10.0), ("live", 1.0)):
        fake.upsert_exec_position(
            conn,
            strategy="crypto_tsmom_daily",
            lane="CRYPTO",
            symbol_or_market="BTCUSDT",
            mode=mode,
            side="long",
            qty=qty,
            avg_price=100.0,
            realized_pnl_usd=-5.0 if mode == "live" else -1000.0,
        )
    fake.controls["crypto_tsmom_daily"]["bankroll_usd"] = 200.0
    # -$35 is 17.5% of $200: inside the old 15% stop, outside the 20% stop.
    assert not check_cumulative_loss(
        conn, settings, fake, "crypto_tsmom_daily", prices={"BTCUSDT": 70.0}
    )
    assert check_cumulative_loss(
        conn, settings, fake, "crypto_tsmom_daily", prices={"BTCUSDT": 65.0}
    )
    assert fake.controls["crypto_tsmom_daily"]["halt_reason"] == "cumulative_loss_limit"
    assert len(alerts) == 1
