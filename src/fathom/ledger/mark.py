from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any

from fathom.adapters.cex_spot import CexSpotAdapter
from fathom.ledger.equity import mark_equity, record_equity_snapshot

logger = logging.getLogger("fathom.ledger.mark")


def _view(row: dict) -> SimpleNamespace:
    return SimpleNamespace(
        symbol_or_market=row["symbol_or_market"],
        qty=float(row["qty"]),
        avg_price=float(row["avg_price"]),
        realized_pnl_usd=float(row["realized_pnl_usd"]),
    )


def mark_open_positions(
    conn,
    settings,
    repos,
    *,
    cex_adapter: Any = None,
    poly_adapter: Any = None,
) -> dict:
    """Mark CRYPTO and PRED positions (including closed realized PnL) into equity_snapshots.

    Price fetches and the equity table are both optional. A failure here must not fail exec.
    """
    detail: dict = {"marked": 0, "halted": [], "snapshots": 0}
    try:
        positions = list(repos.list_exec_positions(conn))
    except Exception:
        logger.exception("mark skipped: positions unreadable")
        return detail
    if not positions:
        return detail

    crypto_open = {
        str(p["symbol_or_market"])
        for p in positions
        if float(p["qty"]) > 0 and p.get("lane") == "CRYPTO"
    }
    pred_open = {
        str(p["symbol_or_market"])
        for p in positions
        if float(p["qty"]) > 0 and p.get("lane") == "PRED"
    }

    prices: dict[str, float] = {}
    if crypto_open:
        owns_cex = cex_adapter is None
        adapter = cex_adapter or CexSpotAdapter(settings)
        try:
            for symbol in crypto_open:
                try:
                    snap = adapter.snapshot(symbol)
                except Exception:
                    logger.warning("mark price failed for %s", symbol, exc_info=True)
                    continue
                if snap.mid_price is not None:
                    prices[symbol] = float(snap.mid_price)
        finally:
            if owns_cex:
                adapter.close()

    if pred_open and hasattr(repos, "insert_snapshot"):
        poly = poly_adapter
        owns_poly = poly is None
        try:
            if poly is None:
                from fathom.adapters.polymarket import PolymarketAdapter

                poly = PolymarketAdapter(settings)
            fresh = poly.current_prices(sorted(pred_open))
            for sym, snap in fresh.items():
                if snap.yes_price is None:
                    continue
                try:
                    # A savepoint keeps a failed write from aborting the execution transaction.
                    if conn is not None and hasattr(conn, "transaction"):
                        with conn.transaction():
                            repos.insert_snapshot(conn, snap)
                    else:
                        repos.insert_snapshot(conn, snap)
                    prices[sym] = float(snap.yes_price)
                except Exception:
                    logger.warning("pred mark snapshot write failed for %s", sym, exc_info=True)
        except Exception:
            logger.warning("pred mark fetch failed", exc_info=True)
        finally:
            if owns_poly and poly is not None:
                poly.close()
        detail["pred_stale"] = len(pred_open - set(prices))

    missing_pred = pred_open - set(prices)
    if missing_pred and hasattr(repos, "latest_pred_prices"):
        try:
            if conn is not None and hasattr(conn, "transaction"):
                with conn.transaction():
                    prices.update(repos.latest_pred_prices(conn, missing_pred))
            else:
                prices.update(repos.latest_pred_prices(conn, missing_pred))
        except Exception:
            logger.warning("pred mark prices failed", exc_info=True)

    # Fallback to avg_price for any open position whose live quote failed so MTM never drops to 0.
    for row in positions:
        if float(row["qty"]) > 0:
            sym = str(row["symbol_or_market"])
            if sym not in prices:
                prices[sym] = float(row["avg_price"])

    grouped: dict[tuple[str, str], list[dict]] = {}
    for row in positions:
        grouped.setdefault((str(row["strategy"]), str(row["mode"])), []).append(row)

    for (strategy, mode), rows in grouped.items():
        views = [_view(row) for row in rows]
        realized = sum(v.realized_pnl_usd for v in views)
        controls = repos.get_exec_controls(conn, strategy) or {}
        bankroll = float(controls.get("bankroll_usd") or 0)
        point = mark_equity(views, prices, bankroll_usd=bankroll, realized=realized)
        if record_equity_snapshot(conn, repos, strategy=strategy, mode=mode, point=point):
            detail["snapshots"] += 1

        if mode == "live":
            from fathom.exec.safety import check_cumulative_loss

            if check_cumulative_loss(
                conn, settings, repos, strategy, prices=prices, position_rows=rows
            ):
                detail["halted"].append(strategy)
                detail["marked"] += sum(1 for r in rows if float(r["qty"]) > 0)
                continue

        limit = float(controls.get("daily_loss_limit_usd") or 0)
        if mode != "paper" and limit > 0:
            today_change = None
            if hasattr(repos, "today_equity_change"):
                today_change = repos.today_equity_change(
                    conn, strategy, mode, current_equity=point.equity
                )
            if today_change is None:
                today_change = float(repos.today_exec_pnl(conn, strategy, mode))
            if today_change <= -abs(limit):
                repos.halt_exec_strategy(conn, strategy, reason="drawdown")
                detail["halted"].append(strategy)

        detail["marked"] += sum(1 for r in rows if float(r["qty"]) > 0)
    return detail
