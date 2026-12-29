from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from fathom.core.config import Settings, get_settings
from fathom.db.connection import connect

logger = logging.getLogger("fathom.periodic")

INTERVALS = {
    "scan": timedelta(hours=2),
    "history": timedelta(minutes=15),
    "settle": timedelta(hours=1),
    "arb_census": timedelta(minutes=15),
}
RETRY_AFTER_FAILURE = timedelta(minutes=10)


def _value(row: Any, key: str, index: int = 0) -> Any:
    if row is None:
        return None
    return row.get(key) if isinstance(row, dict) else row[index]


def run_scan() -> int:
    from fathom.jobs import scan

    return scan.run()


def run_settle() -> int:
    from fathom.jobs import settle

    return settle.run()


def run_history() -> int:
    import httpx

    from fathom.adapters.cex_spot import CexSpotAdapter
    from fathom.db import repos
    from fathom.db.connection import connection
    from fathom.history.collect import clob_book_fetcher
    from fathom.history.collect import run_history as collect

    settings = get_settings()
    cex = CexSpotAdapter(settings)
    client = httpx.Client(timeout=20.0)
    try:
        with connection(settings) as conn:
            job_id = repos.start_job_run(conn, "history")
            conn.commit()
            detail = collect(
                conn,
                settings,
                cex=cex,
                fetch_book=clob_book_fetcher(settings, client),
            )
            status = "error" if detail["errors"] else "ok"
            repos.finish_job_run(
                conn,
                job_id,
                status=status,
                detail=detail,
                error="; ".join(detail["errors"]) or None,
            )
            conn.commit()
            logger.info("history done: %s", detail)
            return 1 if detail["errors"] else 0
    finally:
        client.close()
        cex.close()


def run_arb_census() -> int:
    from fathom.jobs.arb_census import run

    return run()


def run_periodic(
    job: str,
    fn: Callable[[], int],
    *,
    settings: Settings | None = None,
    force: bool = False,
) -> int:
    """Run a job under a database lock unless it already succeeded within its interval."""
    settings = settings or get_settings()
    interval = INTERVALS[job]
    key = f"fathom:periodic:{job}"
    conn = connect(settings, autocommit=True)
    acquired = False
    try:
        row = conn.execute(
            "SELECT pg_try_advisory_lock(hashtext(%s)) AS locked", (key,)
        ).fetchone()
        acquired = bool(_value(row, "locked"))
        if not acquired:
            logger.info("%s skipped: another runner holds the lock", job)
            return 0
        if not force:
            # Measure from the start so a long scan still repeats every two hours.
            recent = conn.execute(
                """
                SELECT id FROM job_runs
                WHERE job_name = %s AND status = 'ok'
                  AND started_at > NOW() - make_interval(secs => %s)
                LIMIT 1
                """,
                (job, interval.total_seconds()),
            ).fetchone()
            if recent is not None:
                logger.info("%s skipped: completed within the last %s", job, interval)
                return 0
            failed = conn.execute(
                """
                SELECT status FROM job_runs
                WHERE job_name = %s
                  AND started_at > NOW() - make_interval(secs => %s)
                ORDER BY started_at DESC
                LIMIT 1
                """,
                (job, RETRY_AFTER_FAILURE.total_seconds()),
            ).fetchone()
            if failed is not None and _value(failed, "status") in {"error", "running"}:
                logger.info("%s skipped: waiting before retrying", job)
                return 0
        return fn()
    finally:
        try:
            if acquired:
                conn.execute("SELECT pg_advisory_unlock(hashtext(%s))", (key,))
        finally:
            conn.close()
