from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import psycopg

from fathom.db import repos
from fathom.exec.adapters.binance_live import BinanceLiveAdapter


@dataclass(frozen=True)
class ReconcileResult:
    ok: bool
    reason: str
    details: dict[str, Any]


def reconcile_live_crypto(
    conn: psycopg.Connection,
    *,
    strategy: str,
    adapter: BinanceLiveAdapter,
) -> ReconcileResult:
    """Compare open venue orders count vs pending live orders; halt on mismatch."""
    stale = conn.execute(
        """
        SELECT COUNT(*)::int AS n FROM exec_orders
        WHERE strategy = %s AND mode = 'live' AND status = 'pending'
          AND created_at < NOW() - INTERVAL '120 seconds'
        """,
        (strategy,),
    ).fetchone()
    stale_n = int(stale["n"]) if stale else 0
    if stale_n > 0:
        repos.halt_exec_strategy(conn, strategy, reason="stale_pending_live_order")
        return ReconcileResult(
            False,
            "stale_pending_live_order",
            {"stale_pending": stale_n},
        )

    try:
        open_orders = adapter.fetch_open_orders()
    except Exception as exc:  # noqa: BLE001
        repos.halt_exec_strategy(conn, strategy, reason=f"reconcile_fetch:{exc}")
        return ReconcileResult(False, "fetch_failed", {"error": str(exc)})

    pending = repos.count_exec_orders(
        conn, strategy=strategy, mode="live", statuses=("pending", "submitted")
    )
    # Soft check: if we think nothing is open but venue has orders, halt
    if pending == 0 and len(open_orders) > 0:
        repos.halt_exec_strategy(conn, strategy, reason="reconcile_orphan_venue_orders")
        return ReconcileResult(
            False,
            "orphan_venue_orders",
            {"venue_open": len(open_orders), "ledger_pending": pending},
        )
    return ReconcileResult(True, "ok", {"venue_open": len(open_orders), "ledger_pending": pending})
