from __future__ import annotations

import pytest

from fathom.core.config import Settings
from fathom.jobs import periodic


class FakeConn:
    def __init__(self, *, locked=True, recent=False, last_status=None):
        self.locked = locked
        self.recent = recent
        self.last_status = last_status
        self.closed = False
        self.unlocked = False

    def execute(self, sql, params=None):
        if "pg_try_advisory_lock" in sql:
            row = {"locked": self.locked}
        elif "pg_advisory_unlock" in sql:
            self.unlocked = True
            row = {}
        elif "status = 'ok'" in sql:
            row = {"id": 1} if self.recent else None
        else:
            row = {"status": self.last_status} if self.last_status else None

        class R:
            def fetchone(self_inner):
                return row

        return R()

    def close(self):
        self.closed = True


@pytest.mark.parametrize("job", ["scan", "history", "settle", "arb_census"])
@pytest.mark.parametrize(
    ("conn_args", "force", "expected"),
    [
        ({}, False, 1),
        ({"recent": True}, False, 0),
        ({"locked": False}, False, 0),
        ({"locked": False}, True, 0),
        ({"recent": True}, True, 1),
        ({"last_status": "error"}, False, 0),
    ],
)
def test_periodic_jobs_respect_lock_and_interval(monkeypatch, job, conn_args, force, expected):
    conn = FakeConn(**conn_args)
    monkeypatch.setattr(periodic, "connect", lambda *a, **k: conn)
    calls = []

    def run():
        calls.append(job)
        return 0

    assert periodic.run_periodic(job, run, settings=Settings(), force=force) == 0
    assert len(calls) == expected
    assert conn.closed
    assert conn.unlocked == conn_args.get("locked", True)


def test_periodic_releases_lock_after_failure(monkeypatch):
    conn = FakeConn()
    monkeypatch.setattr(periodic, "connect", lambda *a, **k: conn)

    def fail():
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        periodic.run_periodic("scan", fail, settings=Settings())
    assert conn.unlocked and conn.closed
