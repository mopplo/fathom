from __future__ import annotations

from datetime import UTC, datetime, timedelta

from exec_fakes import FakeConn, FakeRepos
from fathom.adapters.cex_spot import CexSpotAdapter
from fathom.core.config import Settings
from fathom.exec import engine as engine_mod
from fathom.exec.strategies.tsmom import collect_tsmom_signals


def _adapter(closes: list[float]) -> CexSpotAdapter:
    day = 86_400_000
    start = datetime.now(UTC) - timedelta(days=len(closes) + 1)
    start_ms = int(start.timestamp() * 1000)
    rows = [
        [start_ms + i * day, c, c, c, c, 1, start_ms + (i + 1) * day - 1]
        for i, c in enumerate(closes)
    ]
    return CexSpotAdapter(klines_by_symbol={"BTCUSDT": rows}, symbols=["BTCUSDT"])


def _engine(monkeypatch, fake: FakeRepos, closes: list[float]):
    adapter = _adapter(closes)

    def collect(**kwargs):
        return collect_tsmom_signals(**kwargs, adapter=adapter)

    monkeypatch.setattr(engine_mod, "resolve_strategy", lambda name: collect)
    settings = Settings.model_validate({"PAPER_SYMBOLS": "BTCUSDT"})
    return engine_mod.ExecutionEngine(FakeConn(), settings, store=fake)  # type: ignore[arg-type]


def test_tsmom_buy_is_attributed_to_tsmom(monkeypatch):
    fake = FakeRepos()
    engine = _engine(monkeypatch, fake, [100.0 + i for i in range(70)])
    result = engine.run_strategy("crypto_tsmom_daily", force_mode="paper")
    assert result["fills"] == 1
    assert fake.orders[-1]["strategy"] == "crypto_tsmom_daily"
    assert ("crypto_tsmom_daily", "BTCUSDT", "paper") in fake.positions
    assert ("cex_ma_paper", "BTCUSDT", "paper") not in fake.positions


def test_tsmom_sells_its_own_position(monkeypatch):
    fake = FakeRepos()
    for strategy, qty in (("crypto_tsmom_daily", 0.2), ("cex_ma_paper", 0.4)):
        fake.positions[(strategy, "BTCUSDT", "paper")] = {
            "strategy": strategy,
            "lane": "CRYPTO",
            "symbol_or_market": "BTCUSDT",
            "mode": "paper",
            "side": "long",
            "qty": qty,
            "avg_price": 100.0,
            "realized_pnl_usd": 0.0,
        }
    engine = _engine(monkeypatch, fake, [200.0 - i for i in range(70)])
    signals = engine.collect_signals("crypto_tsmom_daily")
    assert len(signals) == 1
    assert signals[0].strategy == "crypto_tsmom_daily"
    assert signals[0].side == "sell"
    assert signals[0].qty == 0.2
    assert signals[0].signal_key.startswith("crypto_tsmom_daily:")


def test_ensemble_enters_once_and_stores_components(monkeypatch):
    fake = FakeRepos()
    engine = _engine(monkeypatch, fake, [100.0 + i for i in range(70)])
    assert engine.run_strategy("crypto_tsmom_daily", force_mode="paper")["fills"] == 1
    pos = fake.positions[("crypto_tsmom_daily", "BTCUSDT", "paper")]
    assert set(pos["trend_components"]) == {"20", "30", "60"}
    assert all(v > 0 for v in pos["trend_components"].values())
    assert engine.collect_signals("crypto_tsmom_daily") == []
