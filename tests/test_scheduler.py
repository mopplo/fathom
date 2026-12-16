from datetime import UTC, datetime, timedelta

from exec_fakes import FakeRepos
from fathom.runner.locks import try_strategy_lock
from fathom.runner.scheduler import due_strategies
from fathom.runner.store import ExecStore
from fathom.strategy.registry import load_specs


def test_due_strategies_respect_cadence():
    specs = load_specs()
    now = datetime(2026, 1, 1, 2, tzinfo=UTC)
    last = {"cex_ma_paper": now - timedelta(minutes=10)}
    due = due_strategies(["cex_ma", "pred_edge"], last, now, specs)
    assert due == ["pred_edge"]
    assert "cex_ma" in due_strategies(
        ["cex_ma"],
        {"cex_ma_paper": now - timedelta(hours=2)},
        now,
        specs,
    )


def test_lock_false_when_held():
    class Conn:
        def execute(self, *_a, **_k):
            return self

        def fetchone(self):
            return {"locked": False}

    assert try_strategy_lock(Conn(), "cex_ma") is False


def test_fake_repos_is_an_exec_store():
    store: ExecStore = FakeRepos()
    assert store.get_open_exposure_usd(None) == 0.0
