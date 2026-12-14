from __future__ import annotations

from dataclasses import dataclass

import psycopg

from fathom.core.config import Settings


@dataclass(frozen=True)
class LiveGateResult:
    allow: bool
    reason: str


def check_live_gate(
    conn: psycopg.Connection,
    *,
    strategy: str,
    settings: Settings,
    db_mode: str,
) -> LiveGateResult:
    if not settings.exec_live_enabled:
        return LiveGateResult(False, "exec_live_enabled_false")
    if db_mode != "live":
        return LiveGateResult(False, "db_mode_not_live")

    row = conn.execute(
        """
        SELECT
          COUNT(*) FILTER (WHERE qty = 0 AND realized_pnl_usd IS NOT NULL) AS closed_hint,
          COALESCE(SUM(realized_pnl_usd), 0) AS realized
        FROM exec_positions
        WHERE strategy = %s AND mode = 'paper'
        """,
        (strategy,),
    ).fetchone()
    realized = float(row["realized"]) if row else 0.0

    fills = conn.execute(
        """
        SELECT
          COUNT(*)::int AS n_fills,
          MIN(created_at) AS first_at,
          MAX(created_at) AS last_at
        FROM exec_orders o
        WHERE o.strategy = %s AND o.mode = 'paper' AND o.status = 'filled'
        """,
        (strategy,),
    ).fetchone()
    n_fills = int(fills["n_fills"]) if fills else 0
    first_at = fills["first_at"] if fills else None
    last_at = fills["last_at"] if fills else None

    # Closed trades ≈ sell fills for CRYPTO; for PRED use filled buys that later settled.
    sells = conn.execute(
        """
        SELECT COUNT(*)::int AS n
        FROM exec_orders
        WHERE strategy = %s AND mode = 'paper' AND status = 'filled' AND side = 'sell'
        """,
        (strategy,),
    ).fetchone()
    closed = int(sells["n"]) if sells else 0
    min_closed = settings.exec_live_min_closed_trades
    if closed < min_closed and n_fills < min_closed:
        return LiveGateResult(
            False,
            f"insufficient_paper_trades:{max(closed, n_fills)}<{min_closed}",
        )

    if first_at is None or last_at is None:
        return LiveGateResult(False, "no_paper_history")
    span_days = (last_at - first_at).total_seconds() / 86400.0
    if span_days < settings.exec_live_min_paper_days:
        return LiveGateResult(
            False,
            f"insufficient_paper_days:{span_days:.1f}<{settings.exec_live_min_paper_days}",
        )

    # Realized from closed sells: approximate via fills PnL not stored; use positions realized
    if realized <= 0:
        # Fallback: compute sell-buy matched rough PnL from fills
        pnl_row = conn.execute(
            """
            SELECT COALESCE(SUM(
              CASE WHEN o.side = 'sell' THEN f.price * f.qty - f.fee_usd
                   ELSE -(f.price * f.qty + f.fee_usd) END
            ), 0) AS pnl
            FROM exec_fills f
            JOIN exec_orders o ON o.id = f.order_id
            WHERE o.strategy = %s AND o.mode = 'paper'
            """,
            (strategy,),
        ).fetchone()
        realized = float(pnl_row["pnl"]) if pnl_row else 0.0
    if realized <= 0:
        return LiveGateResult(False, "paper_pnl_not_positive")

    return LiveGateResult(True, "ok")
