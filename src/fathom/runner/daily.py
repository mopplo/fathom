from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

DAILY_STRATEGIES = {"crypto_tsmom_daily"}
DAILY_DELAY = timedelta(minutes=1)
DAILY_RETRY = timedelta(minutes=10)


def daily_start(now: datetime) -> datetime:
    now = now.astimezone(UTC)
    return now.replace(hour=0, minute=0, second=0, microsecond=0) + DAILY_DELAY


def daily_due(now: datetime, row: dict[str, Any] | None) -> bool:
    if now.astimezone(UTC) < daily_start(now):
        return False
    if row is None:
        return True
    if row["status"] == "ok":
        return False
    started = row["started_at"]
    return now - started >= DAILY_RETRY


def begin_daily(conn: Any, strategy: str, mode: str, now: datetime) -> bool:
    """Claim today's run. Caller holds the strategy lock."""
    day = now.astimezone(UTC).date()
    row = conn.execute(
        "SELECT status, started_at FROM exec_daily_runs WHERE strategy=%s AND mode=%s AND day=%s",
        (strategy, mode, day),
    ).fetchone()
    if not daily_due(now, dict(row) if row else None):
        return False
    claimed = conn.execute(
        """
        INSERT INTO exec_daily_runs (strategy, mode, day, status, started_at)
        VALUES (%s, %s, %s, 'running', %s)
        ON CONFLICT (strategy, mode, day) DO UPDATE
          SET status='running', started_at=EXCLUDED.started_at, finished_at=NULL,
              attempts=exec_daily_runs.attempts + 1
          WHERE exec_daily_runs.status <> 'ok'
            AND exec_daily_runs.started_at <= %s
        RETURNING strategy
        """,
        (strategy, mode, day, now, now - DAILY_RETRY),
    ).fetchone()
    conn.commit()
    return claimed is not None


def finish_daily(
    conn: Any, strategy: str, mode: str, now: datetime, detail: dict[str, Any]
) -> None:
    status = "retry" if detail.get("retry") else "ok"
    conn.execute(
        """
        UPDATE exec_daily_runs
        SET status=%s, finished_at=NOW(), detail=%s::jsonb
        WHERE strategy=%s AND mode=%s AND day=%s
        """,
        (status, json.dumps(detail, default=str), strategy, mode, now.astimezone(UTC).date()),
    )
    conn.commit()
