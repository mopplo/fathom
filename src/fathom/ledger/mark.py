from __future__ import annotations

import logging
from types import SimpleNamespace

from fathom.adapters.cex_spot import CexSpotAdapter
from fathom.ledger.equity import mark_equity, maybe_halt_on_drawdown, record_equity_snapshot

logger = logging.getLogger("fathom.ledger.mark")


def _view(row: dict) -> SimpleNamespace:
    return SimpleNamespace(
        symbol_or_market=row["symbol_or_market"],
        qty=float(row["qty"]),
        avg_price=float(row["avg_price"]),
        realized_pnl_usd=float(row["realized_pnl_usd"]),
    )


def mark_open_positions(conn, settings, repos) -> dict:
    """Mark crypto positions and halt when realized-today plus floating pnl breaks the limit.

    Price fetches and the equity table are both optional. A failure here must not fail exec.
    """
    detail: dict = {"marked": 0, "halted": [], "snapshots": 0}
    try:
        positions = list(repos.list_exec_positions(conn))
    except Exception:
        logger.exception("mark skipped: positions unreadable")
        return detail
    open_rows = [p for p in positions if float(p["qty"]) > 0 and p.get("lane") == "CRYPTO"]
    if not open_rows:
        return detail
    prices: dict[str, float] = {}
    adapter = CexSpotAdapter(settings)
    try:
        for symbol in {p["symbol_or_market"] for p in open_rows}:
            try:
                snap = adapter.snapshot(symbol)
            except Exception:
                logger.warning("mark price failed for %s", symbol, exc_info=True)
                continue
            if snap.mid_price is not None:
                prices[symbol] = float(snap.mid_price)
    finally:
        adapter.close()
    if not prices:
        return detail

    grouped: dict[tuple[str, str], list] = {}
    for row in open_rows:
        grouped.setdefault((row["strategy"], row["mode"]), []).append(row)

    for (strategy, mode), rows in grouped.items():
        views = [_view(row) for row in rows]
        realized = sum(v.realized_pnl_usd for v in views)
        controls = repos.get_exec_controls(conn, strategy) or {}
        bankroll = float(controls.get("bankroll_usd") or 0)
        point = mark_equity(views, prices, bankroll_usd=bankroll, realized=realized)
        if record_equity_snapshot(conn, repos, strategy=strategy, mode=mode, point=point):
            detail["snapshots"] += 1
        today = float(repos.today_exec_pnl(conn, strategy, mode))
        limit = float(controls.get("daily_loss_limit_usd") or 0)
        if mode != "paper" and maybe_halt_on_drawdown(
            conn,
            repos,
            strategy=strategy,
            today_realized=today,
            unrealized=point.unrealized,
            limit_usd=limit,
        ):
            detail["halted"].append(strategy)
        detail["marked"] += len(rows)
    return detail
