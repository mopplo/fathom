from __future__ import annotations

import logging

logger = logging.getLogger("fathom.runner.locks")


def try_strategy_lock(conn, strategy: str) -> bool:
    """Session advisory lock. False means another runner holds it. Failures do not take the lock."""
    key = f"fathom:{strategy}"
    try:
        conn.execute("SAVEPOINT fathom_strategy_lock")
        row = conn.execute(
            "SELECT pg_try_advisory_lock(hashtext(%s)) AS locked",
            (key,),
        ).fetchone()
        conn.execute("RELEASE SAVEPOINT fathom_strategy_lock")
    except Exception:
        logger.warning("advisory lock unavailable for %s; running anyway", strategy, exc_info=True)
        try:
            conn.execute("ROLLBACK TO SAVEPOINT fathom_strategy_lock")
        except Exception:
            conn.rollback()
        return True
    if row is None:
        return False
    if isinstance(row, dict):
        return bool(row.get("locked"))
    return bool(row[0])


def unlock_strategy(conn, strategy: str) -> None:
    key = f"fathom:{strategy}"
    try:
        conn.execute("SELECT pg_advisory_unlock(hashtext(%s))", (key,))
    except Exception:
        logger.warning("advisory unlock failed for %s", strategy, exc_info=True)
        try:
            conn.rollback()
        except Exception:
            pass
