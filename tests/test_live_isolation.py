from dataclasses import replace

from exec_fakes import FakeConn, FakeRepos
from fathom.core.config import Settings
from fathom.exec.engine import ExecutionEngine
from fathom.exec.live_gate import LiveGateResult
from fathom.exec.types import Signal


def _position(fake, mode, qty):
    fake.upsert_exec_position(
        None,
        strategy="crypto_tsmom_daily",
        lane="CRYPTO",
        symbol_or_market="BTCUSDT",
        mode=mode,
        side="long",
        qty=qty,
        avg_price=100.0,
    )


def test_trend_reads_only_positions_for_selected_mode(monkeypatch):
    fake = FakeRepos()
    fake.upsert_exec_controls(None, strategy="crypto_tsmom_daily", lane="CRYPTO", mode="live")
    _position(fake, "paper", 0.5)
    _position(fake, "live", 0.1)
    seen = []

    def collect(**kwargs):
        seen.append({k: v["qty"] for k, v in kwargs["positions"].items()})
        return []

    monkeypatch.setattr("fathom.exec.engine.resolve_strategy", lambda _: collect)
    engine = ExecutionEngine(FakeConn(), Settings(), store=fake)
    engine.collect_signals("crypto_tsmom_daily", force_mode="live")
    engine.collect_signals("crypto_tsmom_daily", force_mode="paper")
    engine.collect_signals("crypto_tsmom_daily")
    assert seen == [{"BTCUSDT": 0.1}, {"BTCUSDT": 0.5}, {"BTCUSDT": 0.1}]


def test_unknown_live_order_blocks_strategy_and_never_falls_back(monkeypatch):
    fake = FakeRepos()
    fake.upsert_exec_controls(
        None, strategy="crypto_tsmom_daily", lane="CRYPTO", mode="live", cooldown_seconds=0
    )
    fake.unresolved_live_orders = lambda _c, strategy: [
        o
        for o in fake.orders
        if o["strategy"] == strategy
        and o["mode"] == "live"
        and o["status"] in ("pending", "submitted", "unknown")
    ]
    allowed = {"value": True}
    monkeypatch.setattr(
        "fathom.exec.engine.check_live_gate",
        lambda *a, **k: LiveGateResult(allowed["value"], "test"),
    )
    monkeypatch.setattr("fathom.exec.safety.alert", lambda *a: None)

    class Live:
        calls = 0

        def place(self, intent):
            self.calls += 1
            raise TimeoutError("timeout")

    live = Live()
    engine = ExecutionEngine(FakeConn(), Settings(), live=live, store=fake)
    sig = Signal(
        strategy="crypto_tsmom_daily",
        lane="CRYPTO",
        venue="cex_spot",
        symbol_or_market="BTCUSDT",
        target="long",
        side="buy",
        price=100.0,
        qty=0.1,
        notional_usd=10.0,
        signal_key="one",
    )
    assert engine.process_signal(sig, force_mode="live")["status"] == "unknown"
    assert fake.orders[0]["status"] == "unknown"
    other = replace(sig, symbol_or_market="ETHUSDT", signal_key="two")
    assert engine.process_signal(other, force_mode="live")["reason"] == "unresolved_live_order"
    assert live.calls == 1

    allowed["value"] = False
    assert engine.process_signal(other, force_mode="live")["status"] == "skipped"
    assert len(fake.orders) == 1

    mismatch = replace(sig, signal_key="three", meta={"position_mode": "paper"})
    assert engine.process_signal(mismatch, force_mode="live")["reason"] == "position_mode_mismatch"
