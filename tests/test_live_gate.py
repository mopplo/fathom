import copy
import json
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from fathom.core.config import Settings
from fathom.exec.live_gate import check_live_gate, evaluate_live_readiness

NOW = datetime(2027, 2, 1, 12, tzinfo=UTC)


class _Result:
    def __init__(self, value):
        self.value = value

    def fetchone(self):
        return self.value

    def fetchall(self):
        return self.value


class _Conn:
    def __init__(self):
        path = Path(__file__).parents[1] / "docs" / "trend-validation-2026-12-29-v4.json"
        saved = json.loads(path.read_text())[-1]
        from fathom.strategy.registry import version_for

        self.bt = {
            "id": 7,
            "strategy_version": version_for("crypto_tsmom_daily"),
            "started_at": datetime.fromisoformat(saved["started_at"]),
            "finished_at": datetime.fromisoformat(saved["finished_at"]),
            "params": saved["params"],
            "report": saved["report"],
        }
        self.started = NOW - timedelta(days=30)
        self.fills = []
        for i in range(5):
            for j, side in enumerate(("buy", "sell")):
                self.fills.append(
                    {
                        "id": i * 2 + j + 1,
                        "price": 100.05 if side == "buy" else 99.95,
                        "qty": 0.1,
                        "created_at": NOW - timedelta(days=20 - i * 2) + timedelta(hours=j),
                        "side": side,
                        "symbol_or_market": "BTCUSDT",
                        "open": 100.0,
                    }
                )
        self.fail = False

    def transaction(self):
        return nullcontext()

    def execute(self, sql, params=None):
        if self.fail:
            raise RuntimeError("database unavailable")
        if "FROM backtest_runs" in sql:
            assert "params ->> 'segment' = 'full'" in sql
            return _Result(self.bt)
        if "FROM exec_paper_epochs" in sql:
            return _Result({"started_at": self.started})
        if "FROM exec_fills" in sql:
            return _Result(self.fills)
        raise AssertionError(sql)


def _settings(**kw):
    return Settings.model_validate(
        {
            "EXEC_LIVE_ENABLED": True,
            "PAPER_SYMBOLS": "BTCUSDT,ETHUSDT",
            "EXEC_LIVE_MIN_PAPER_DAYS": 30,
            "EXEC_LIVE_MIN_CLOSED_TRADES": 5,
            **kw,
        }
    )


def _gate(conn, strategy="crypto_tsmom_daily", settings=None, mode="live", side=None):
    return check_live_gate(
        conn,
        strategy=strategy,
        settings=settings or _settings(),
        db_mode=mode,
        side=side,
    )


@pytest.fixture(autouse=True)
def fixed_now(monkeypatch):
    import fathom.exec.live_gate as mod

    original = mod.evaluate_live_readiness

    def evaluate(*args, **kwargs):
        kwargs.setdefault("now", NOW)
        return original(*args, **kwargs)

    monkeypatch.setattr(mod, "evaluate_live_readiness", evaluate)


def test_live_gate_requires_env_flag():
    result = _gate(None, settings=_settings(EXEC_LIVE_ENABLED=False))
    assert not result.allow
    assert result.reason == "exec_live_enabled_false"


def test_live_gate_requires_db_mode():
    result = _gate(None, mode="paper")
    assert not result.allow
    assert result.reason == "db_mode_not_live"


def test_live_gate_allows_when_all_evidence_passes():
    result = _gate(_Conn())
    assert result.allow
    assert result.reason == "ok"


@pytest.mark.parametrize("strategy", ["cex_ma", "pred_edge"])
def test_other_strategies_remain_paper_only(strategy):
    result = _gate(_Conn(), strategy=strategy)
    assert not result.allow
    assert result.reason == "strategy_not_eligible"


def test_segment_or_failed_backtest_cannot_pass():
    conn = _Conn()
    conn.bt["params"]["segment"] = "out_of_sample"
    assert _gate(conn).reason == "backtest_validation_required"

    conn = _Conn()
    conn.bt["report"] = copy.deepcopy(conn.bt["report"])
    conn.bt["report"]["validation"]["full"]["max_drawdown"] = 0.26
    assert _gate(conn).reason == "backtest_validation_required"

    conn = _Conn()
    conn.bt["strategy_version"] = "old"
    assert _gate(conn).reason == "backtest_validation_required"


def test_paper_days_and_full_closes_are_required():
    conn = _Conn()
    conn.started = NOW - timedelta(days=29, hours=23)
    assert _gate(conn).reason == "insufficient_paper_days"

    conn = _Conn()
    conn.fills[-1]["qty"] = 0.02  # partial exit that is still sellable
    assert _gate(conn).reason == "insufficient_paper_closes"


def test_unsellable_remainder_counts_as_a_full_close():
    from fathom.exec.live_gate import paper_metrics

    fills = []
    for _ in range(5):
        fills.append(
            {
                "symbol_or_market": "BTCUSDT",
                "side": "buy",
                "qty": 0.002,
                "price": 50_000.0,
                "open": 50_000.0,
                "created_at": NOW,
            }
        )
        fills.append(
            {
                "symbol_or_market": "BTCUSDT",
                "side": "sell",
                "qty": 0.00199,
                "price": 50_000.0,
                "open": 50_000.0,
                "created_at": NOW,
            }
        )
    metrics = paper_metrics(fills, slippage_bps=5, now=NOW)
    assert metrics["closed"] == 5


def test_execution_deviation_blocks_entries_but_allows_exits():
    conn = _Conn()
    for f in conn.fills:
        f["price"] = 101.0
    assert _gate(conn).reason == "execution_deviation"
    assert _gate(conn, side="sell").reason == "reduce_only"


def test_missing_data_fails_closed():
    conn = _Conn()
    conn.fills[0]["open"] = None
    assert _gate(conn).reason == "execution_deviation"
    conn.fail = True
    assert _gate(conn).reason == "evaluation_unavailable"


def test_readiness_is_visible_while_live_is_disabled():
    result = evaluate_live_readiness(
        _Conn(),
        strategy="crypto_tsmom_daily",
        settings=_settings(EXEC_LIVE_ENABLED=False),
        now=NOW,
    )
    assert result["ready"]
    assert len(result["checks"]) == 4
