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


def test_mark_open_positions_includes_pred_and_closed_realized_pnl():
    from fathom.core.config import Settings
    from fathom.ledger.mark import mark_open_positions

    snapshots: list[dict] = []

    class FakeCex:
        def snapshot(self, symbol: str):
            assert symbol == "BTCUSDT"
            return SimpleNamespace(mid_price=110.0)

        def close(self) -> None:
            pass

    class Repo:
        def list_exec_positions(self, _conn):
            return [
                {
                    "strategy": "pred_edge_paper",
                    "lane": "PRED",
                    "symbol_or_market": "m-settled",
                    "mode": "paper",
                    "qty": 0.0,
                    "avg_price": 0.34,
                    "realized_pnl_usd": 19.4,
                },
                {
                    "strategy": "pred_edge_paper",
                    "lane": "PRED",
                    "symbol_or_market": "m-open",
                    "mode": "paper",
                    "qty": 50.0,
                    "avg_price": 0.20,
                    "realized_pnl_usd": 0.0,
                },
                {
                    "strategy": "cex_ma_paper",
                    "lane": "CRYPTO",
                    "symbol_or_market": "ETHUSDT",
                    "mode": "paper",
                    "qty": 0.0,
                    "avg_price": 1000.0,
                    "realized_pnl_usd": 5.0,
                },
                {
                    "strategy": "cex_ma_paper",
                    "lane": "CRYPTO",
                    "symbol_or_market": "BTCUSDT",
                    "mode": "paper",
                    "qty": 1.0,
                    "avg_price": 100.0,
                    "realized_pnl_usd": -0.1,
                },
            ]

        def latest_pred_prices(self, _conn, market_ids):
            assert set(market_ids) == {"m-open"}
            return {"m-open": 0.30}

        def get_exec_controls(self, _conn, strategy):
            return {
                "bankroll_usd": 500.0 if strategy == "pred_edge_paper" else 100.0,
                "daily_loss_limit_usd": 25.0 if strategy == "pred_edge_paper" else 5.0,
            }

        def insert_equity_snapshot(self, _conn, **kwargs):
            snapshots.append(kwargs)
            return len(snapshots)

        def today_exec_pnl(self, _conn, _strategy, _mode):
            return 0.0

        def today_equity_change(self, _conn, _strategy, _mode, current_equity=None):
            del current_equity
            return 0.0

    detail = mark_open_positions(
        None, Settings.model_validate({}), Repo(), cex_adapter=FakeCex()
    )
    assert detail["snapshots"] == 2
    by_strat = {s["strategy"]: s for s in snapshots}
    pred = by_strat["pred_edge_paper"]
    assert pred["realized"] == pytest.approx(19.4)
    assert pred["unrealized"] == pytest.approx(5.0)
    assert pred["mtm_value"] == pytest.approx(15.0)
    assert pred["cash"] == pytest.approx(500.0 - 10.0 + 19.4)

    cex = by_strat["cex_ma_paper"]
    assert cex["realized"] == pytest.approx(4.9)
    assert cex["unrealized"] == pytest.approx(10.0)
    assert cex["mtm_value"] == pytest.approx(110.0)
    assert cex["cash"] == pytest.approx(100.0 - 100.0 + 4.9)


def test_maybe_auto_resume_daily_halt():
    from datetime import UTC, datetime

    from fathom.ledger.equity import maybe_auto_resume_daily_halt

    resumed: list[str] = []

    class Repo:
        def resume_exec_strategy(self, _conn, strategy: str) -> None:
            resumed.append(strategy)

    now = datetime(2026, 12, 23, 1, 0, tzinfo=UTC)
    prior_day = datetime(2026, 12, 22, 23, 50, tzinfo=UTC)
    same_day = datetime(2026, 12, 23, 0, 10, tzinfo=UTC)

    # Live strategy halted yesterday on daily_loss_limit -> auto resumes on new UTC day
    assert maybe_auto_resume_daily_halt(
        None,
        Repo(),
        {
            "strategy": "cex_live",
            "mode": "live",
            "halted": True,
            "halt_reason": "daily_loss_limit",
            "updated_at": prior_day,
        },
        now=now,
    )
    assert resumed == ["cex_live"]

    # Live strategy halted earlier today -> stays halted until tomorrow
    assert not maybe_auto_resume_daily_halt(
        None,
        Repo(),
        {
            "strategy": "cex_live",
            "mode": "live",
            "halted": True,
            "halt_reason": "daily_loss_limit",
            "updated_at": same_day,
        },
        now=now,
    )

    # Manual kill never auto-resumes
    assert not maybe_auto_resume_daily_halt(
        None,
        Repo(),
        {
            "strategy": "cex_live",
            "mode": "live",
            "halted": True,
            "halt_reason": "kill",
            "updated_at": prior_day,
        },
        now=now,
    )

    # Paper strategy with stale loss halt clears immediately so badge is truthful
    assert maybe_auto_resume_daily_halt(
        None,
        Repo(),
        {
            "strategy": "cex_ma_paper",
            "mode": "paper",
            "halted": True,
            "halt_reason": "daily_loss_limit",
            "updated_at": same_day,
        },
        now=now,
    )
    assert resumed == ["cex_live", "cex_ma_paper"]


def test_live_daily_loss_uses_today_equity_change_not_old_floating_loss():
    from fathom.core.config import Settings
    from fathom.ledger.mark import mark_open_positions

    halted: list[str] = []

    class FakeCex:
        def snapshot(self, _symbol: str):
            return SimpleNamespace(mid_price=92.0)

        def close(self) -> None:
            pass

    class Repo:
        def __init__(self, today_change: float) -> None:
            self._today_change = today_change

        def list_exec_positions(self, _conn):
            return [
                {
                    "strategy": "cex_ma_paper",
                    "lane": "CRYPTO",
                    "symbol_or_market": "ETHUSDT",
                    "mode": "live",
                    "qty": 1.0,
                    "avg_price": 100.0,  # -8.0 old unrealized loss
                    "realized_pnl_usd": 0.0,
                }
            ]

        def get_exec_controls(self, _conn, _strategy):
            return {"bankroll_usd": 100.0, "daily_loss_limit_usd": 5.0}

        def insert_equity_snapshot(self, _conn, **_kwargs):
            return 1

        def today_exec_pnl(self, _conn, _strategy, _mode):
            return 0.0

        def today_equity_change(self, _conn, _strategy, _mode, current_equity=None):
            del current_equity
            return self._today_change

        def halt_exec_strategy(self, _conn, strategy: str, reason: str) -> None:
            halted.append(f"{strategy}:{reason}")

    # Old -8 unrealized loss, but 0 change today -> must NOT halt
    mark_open_positions(
        None, Settings.model_validate({}), Repo(today_change=0.0), cex_adapter=FakeCex()
    )
    assert halted == []

    # Dropped -5.5 today -> MUST halt
    mark_open_positions(
        None, Settings.model_validate({}), Repo(today_change=-5.5), cex_adapter=FakeCex()
    )
    assert halted == ["cex_ma_paper:drawdown"]


def test_settlement_fill_preserves_pred_realized_pnl_on_derive():
    from fathom.db import repos

    executed_sql: list[tuple[str, object]] = []

    class FakeCursor:
        def __init__(self, rows):
            self._rows = rows

        def fetchall(self):
            return self._rows

        def fetchone(self):
            return self._rows[0] if self._rows else None

    class RecordingConn:
        def execute(self, sql: str, params=None):
            executed_sql.append((sql, params))
            if "FROM exec_positions" in sql:
                return FakeCursor(
                    [
                        {
                            "strategy": "pred_edge_paper",
                            "lane": "PRED",
                            "symbol_or_market": "m-win",
                            "mode": "paper",
                            "qty": 20.0,
                            "avg_price": 0.4,
                            "realized_pnl_usd": -0.05,
                        }
                    ]
                )
            return FakeCursor([{"id": 1}])

        def rollback(self):
            pass

    n = repos.settle_pred_exec_positions(RecordingConn(), market_id="m-win", outcome_yes=True)  # type: ignore[arg-type]
    assert n == 1
    fill_inserts = [s for s, _ in executed_sql if "INSERT INTO exec_fills" in s]
    assert len(fill_inserts) == 1

    # Rebuilding positions from buy + settlement fill preserves flat qty and realized PnL
    derived = derive_positions(
        [
            FillLot("pred_edge_paper", "PRED", "m-win", "paper", "buy", 20.0, 0.4, 0.05),
            FillLot("pred_edge_paper", "PRED", "m-win", "paper", "sell", 20.0, 1.0, 0.0),
        ]
    )[("pred_edge_paper", "m-win", "paper")]
    assert derived.qty == 0.0
    assert derived.side == "flat"
    assert derived.realized_pnl_usd == pytest.approx(12.0 - 0.05)

