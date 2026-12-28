from __future__ import annotations

import json
import logging
from html import escape
from typing import Any

from fathom.core.config import Settings

logger = logging.getLogger("fathom.exec.safety")

CUMULATIVE_LOSS_LIMIT = 0.15


def alert(settings: Settings, text: str) -> None:
    try:
        from fathom.notify.telegram import TelegramNotifier

        notifier = TelegramNotifier(settings)
        try:
            notifier.send_text(escape(text))
        finally:
            notifier.close()
    except Exception:  # noqa: BLE001
        # Exception text can contain the Telegram request URL.
        logger.error("failed to send execution alert")


def halt_and_alert(
    conn: Any,
    settings: Settings,
    store: Any,
    strategy: str,
    reason: str,
    details: Any = None,
) -> None:
    previous = store.get_exec_controls(conn, strategy) or {}
    same = bool(previous.get("halted")) and previous.get("halt_reason") == reason
    store.halt_exec_strategy(conn, strategy, reason=reason)
    conn.commit()
    if not same:
        text = f"Fathom halted {strategy}: {reason}"
        if details:
            text += "\n" + json.dumps(details, default=str, ensure_ascii=False)[:1500]
        alert(settings, text)


def cumulative_pnl(
    positions: list[dict[str, Any]], prices: dict[str, float]
) -> float:
    total = 0.0
    for p in positions:
        total += float(p.get("realized_pnl_usd") or 0.0)
        qty = float(p.get("qty") or 0.0)
        if qty > 0:
            avg = float(p["avg_price"])
            price = prices.get(str(p["symbol_or_market"]), avg)
            total += qty * (price - avg)
    return total


def check_cumulative_loss(
    conn: Any,
    settings: Settings,
    store: Any,
    strategy: str,
    *,
    quotes: Any = None,
    prices: dict[str, float] | None = None,
    position_rows: list[dict[str, Any]] | None = None,
) -> bool:
    """Halt live trading when realized plus unrealized loss reaches 15% of capital."""
    controls = store.get_exec_controls(conn, strategy)
    if not controls:
        return False
    if controls.get("halted") and controls.get("halt_reason") == "cumulative_loss_limit":
        return True
    source = (
        position_rows
        if position_rows is not None
        else store.list_exec_positions(conn, strategy=strategy, mode="live")
    )
    positions = [dict(p) for p in source]
    marks = dict(prices or {})
    if quotes is not None:
        for p in positions:
            symbol = str(p["symbol_or_market"])
            if float(p["qty"]) > 0 and symbol not in marks:
                q = quotes.fetch("CRYPTO", "cex_spot", symbol)
                marks[symbol] = float(q.bids[0][0])
    pnl = cumulative_pnl(positions, marks)
    bankroll = float(controls.get("bankroll_usd") or 0.0)
    if bankroll > 0 and pnl <= -CUMULATIVE_LOSS_LIMIT * bankroll + 1e-9:
        halt_and_alert(
            conn,
            settings,
            store,
            strategy,
            "cumulative_loss_limit",
            {"pnl_usd": round(pnl, 4), "bankroll_usd": bankroll},
        )
        return True
    return False
