from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fathom.exec.market_rules import MarketRulesError, rules_for
from fathom.exec.types import Signal


def first_trade_after(now: datetime) -> datetime:
    """First paper entry is the next UTC daily run, never the reset day."""
    day = now.astimezone(UTC).date() + timedelta(days=1)
    return datetime(day.year, day.month, day.day, 0, 1, tzinfo=UTC)


def _dust(symbol: str, qty: float, price: float) -> bool:
    if qty <= 1e-12:
        return True
    return not rules_for(symbol).tradable(qty, price)


def ensure_paper_epoch(
    engine: Any, strategy: str, *, now: datetime | None = None
) -> dict[str, Any]:
    """Close legacy trend paper positions at current prices and start a new evaluation."""
    conn = engine.conn
    now = now or datetime.now(UTC)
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
    started = row["started_at"]
    if started is not None:
        if started.tzinfo is None:
            started = started.replace(tzinfo=UTC)
        if now < started:
            return {"ok": True, "deferred": True}
        return {"ok": True}

    positions = engine.store.list_exec_positions(conn, strategy=strategy, mode="paper")
    for pos in positions:
        qty = float(pos["qty"])
        price = float(pos["avg_price"])
        symbol = str(pos["symbol_or_market"])
        try:
            if _dust(symbol, qty, price):
                continue
            sell_qty = rules_for(symbol).floor_qty(qty)
        except MarketRulesError:
            return {"ok": False, "reason": "rules_unavailable"}
        signal = Signal(
            strategy=strategy,
            lane="CRYPTO",
            venue="cex_spot",
            symbol_or_market=symbol,
            target="flat",
            side="sell",
            price=price,
            qty=sell_qty,
            notional_usd=sell_qty * price,
            signal_key=f"paper-reset:{strategy}:{symbol}:{uuid.uuid4().hex}",
            meta={"paper_reset": True, "event_key": symbol},
        )
        result = engine.process_signal(signal, force_mode="paper")
        if result.get("order_id"):
            conn.execute(
                "UPDATE exec_orders SET data_flag='legacy_reset' WHERE id=%s",
                (result["order_id"],),
            )
            conn.commit()
        if result.get("status") not in {"filled", "partial"}:
            return {"ok": False, "reason": result.get("reason") or result.get("status")}

    remaining = engine.store.list_exec_positions(conn, strategy=strategy, mode="paper")
    try:
        open_left = [
            p
            for p in remaining
            if not _dust(str(p["symbol_or_market"]), float(p["qty"]), float(p["avg_price"]))
        ]
    except MarketRulesError:
        return {"ok": False, "reason": "rules_unavailable"}
    if open_left:
        return {"ok": False, "reason": "legacy_positions_open"}
    baseline = sum(float(p["realized_pnl_usd"]) for p in remaining)
    started_at = first_trade_after(now)
    conn.execute(
        """
        UPDATE exec_paper_epochs
        SET started_at=%s, baseline_realized_usd=%s
        WHERE strategy=%s AND started_at IS NULL
        """,
        (started_at, baseline, strategy),
    )
    conn.commit()
    return {"ok": True, "reset": True, "deferred": True}
