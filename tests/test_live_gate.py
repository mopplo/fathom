from datetime import UTC, datetime, timedelta

from fathom.core.config import Settings
from fathom.exec.live_gate import check_live_gate


class _FakeConn:
    def __init__(self, responses: list):
        self._responses = list(responses)

    def execute(self, *_args, **_kwargs):
        class R:
            def __init__(self, row):
                self._row = row

            def fetchone(self):
                return self._row

        if not self._responses:
            return R(None)
        return R(self._responses.pop(0))


def test_live_gate_requires_env_flag():
    settings = Settings.model_validate({"EXEC_LIVE_ENABLED": False})
    conn = _FakeConn([])
    r = check_live_gate(conn, strategy="cex_ma_paper", settings=settings, db_mode="live")
    assert not r.allow
    assert r.reason == "exec_live_enabled_false"


def test_live_gate_requires_db_mode():
    settings = Settings.model_validate({"EXEC_LIVE_ENABLED": True})
    conn = _FakeConn([])
    r = check_live_gate(conn, strategy="cex_ma_paper", settings=settings, db_mode="paper")
    assert not r.allow
    assert r.reason == "db_mode_not_live"


def test_live_gate_insufficient_trades():
    settings = Settings.model_validate(
        {
            "EXEC_LIVE_ENABLED": True,
            "EXEC_LIVE_MIN_CLOSED_TRADES": 20,
            "EXEC_LIVE_MIN_PAPER_DAYS": 14,
        }
    )
    now = datetime.now(UTC)
    conn = _FakeConn(
        [
            {"closed_hint": 0, "realized": 0},
            {"first_at": now - timedelta(days=1), "last_at": now},
            {"n": 1},
        ]
    )
    r = check_live_gate(conn, strategy="cex_ma_paper", settings=settings, db_mode="live")
    assert not r.allow
    assert "insufficient_closed_trades" in r.reason


def test_live_gate_requires_closed_not_just_fills():
    settings = Settings.model_validate(
        {
            "EXEC_LIVE_ENABLED": True,
            "EXEC_LIVE_MIN_CLOSED_TRADES": 20,
            "EXEC_LIVE_MIN_PAPER_DAYS": 14,
        }
    )
    now = datetime.now(UTC)
    conn = _FakeConn(
        [
            {"closed_hint": 0, "realized": 10.0},
            {"first_at": now - timedelta(days=20), "last_at": now},
            {"n": 3},  # many fills but only 3 closed sells
        ]
    )
    r = check_live_gate(conn, strategy="cex_ma_paper", settings=settings, db_mode="live")
    assert not r.allow
    assert r.reason.startswith("insufficient_closed_trades")
