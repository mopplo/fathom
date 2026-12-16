from fathom.exec.reconcile import reconcile_live_crypto


class _FakeConn:
    def __init__(self, stale_n: int):
        self._stale_n = stale_n
        self.halted = []

    def execute(self, *_args, **_kwargs):
        class R:
            def __init__(self, row):
                self._row = row

            def fetchone(self):
                return self._row

        return R({"n": self._stale_n})


class _FakeRepos:
    def __init__(self, conn: _FakeConn):
        self.conn = conn

    def halt_exec_strategy(self, _conn, strategy, *, reason):
        self.conn.halted.append((strategy, reason))

    def count_exec_orders(self, *_args, **_kwargs):
        return 0


class _Adapter:
    def fetch_open_orders(self, _symbol=None):
        return []


def test_reconcile_halts_on_stale_pending(monkeypatch):
    conn = _FakeConn(stale_n=1)
    fake = _FakeRepos(conn)
    monkeypatch.setattr("fathom.exec.reconcile.repos", fake)
    result = reconcile_live_crypto(conn, strategy="cex_ma_paper", adapter=_Adapter())  # type: ignore[arg-type]
    assert not result.ok
    assert result.reason == "stale_pending_live_order"
    assert conn.halted == [("cex_ma_paper", "stale_pending_live_order")]
