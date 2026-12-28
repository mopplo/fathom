from __future__ import annotations

import uuid
from typing import Any

from fathom.exec.types import Signal


def ensure_paper_epoch(engine: Any, strategy: str) -> dict[str, Any]:
    """Close legacy trend paper positions at current prices and start a new evaluation."""
    conn = engine.conn
    row = conn.execute(
        "SELECT started_at FROM exec_paper_epochs WHERE strategy=%s", (strategy,)
    ).fetchone()
    if row is None:
        conn.execute(
            """
            INSERT INTO exec_paper_epochs (strategy, started_at)
            VALUES (%s, NOW()) ON CONFLICT (strategy) DO NOTHING
            """,
            (strategy,),
        )
        conn.commit()
        return {"ok": True}
    if row["started_at"] is not None:
        return {"ok": True}

    positions = engine.store.list_exec_positions(conn, strategy=strategy, mode="paper")
    for pos in positions:
        qty = float(pos["qty"])
        if qty <= 0:
            continue
        price = float(pos["avg_price"])
        signal = Signal(
            strategy=strategy,
            lane="CRYPTO",
            venue="cex_spot",
            symbol_or_market=str(pos["symbol_or_market"]),
            target="flat",
            side="sell",
            price=price,
            qty=qty,
            notional_usd=qty * price,
            signal_key=f"paper-reset:{strategy}:{pos['symbol_or_market']}:{uuid.uuid4().hex}",
            meta={"paper_reset": True, "event_key": str(pos["symbol_or_market"])},
        )
        result = engine.process_signal(signal, force_mode="paper")
        if result.get("order_id"):
            conn.execute(
                "UPDATE exec_orders SET data_flag='legacy_reset' WHERE id=%s",
                (result["order_id"],),
            )
            conn.commit()
        if result.get("status") != "filled":
            return {"ok": False, "reason": result.get("reason") or result.get("status")}

    remaining = engine.store.list_exec_positions(conn, strategy=strategy, mode="paper")
    if any(float(p["qty"]) > 1e-12 for p in remaining):
        return {"ok": False, "reason": "legacy_positions_open"}
    baseline = sum(float(p["realized_pnl_usd"]) for p in remaining)
    conn.execute(
        """
        UPDATE exec_paper_epochs
        SET started_at=NOW(), baseline_realized_usd=%s
        WHERE strategy=%s AND started_at IS NULL
        """,
        (baseline, strategy),
    )
    conn.commit()
    return {"ok": True, "reset": True}
