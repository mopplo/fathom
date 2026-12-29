from __future__ import annotations

import json
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg

from fathom.db import repos
from fathom.exec.adapters.binance_live import BinanceLiveAdapter, _collect_fees


@dataclass(frozen=True)
class ReconcileResult:
    ok: bool
    reason: str
    details: dict[str, Any]


def _close(a: float, b: float, tolerance: float = 1e-8) -> bool:
    return abs(a - b) <= max(tolerance, 1e-9 * max(abs(a), abs(b)))


def _json(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        return dict(json.loads(value))
    return dict(value or {})


def resolve_unknown_orders(
    conn: psycopg.Connection,
    *,
    strategy: str,
    adapter: BinanceLiveAdapter,
) -> list[int]:
    """Record confirmed outcomes of unresolved live orders. Never resend an order."""
    from fathom.exec.engine import ExecutionEngine

    engine = ExecutionEngine(conn, adapter.settings, live=adapter)
    unresolved: list[int] = []
    for pending in repos.unresolved_live_orders(conn, strategy):
        row = conn.execute(
            "SELECT * FROM exec_orders WHERE id = %s FOR UPDATE", (pending["id"],)
        ).fetchone()
        if not row or row["status"] not in ("pending", "submitted", "unknown"):
            conn.commit()
            continue
        result = adapter.query_order(
            str(row["symbol_or_market"]),
            str(row["client_order_id"]),
            side=str(row["side"]),
            qty=float(row["qty"]),
            limit_price=float(row["limit_price"] or 0),
        )
        order_id = int(row["id"])
        if result.status not in ("filled", "partial", "rejected"):
            repos.update_exec_order_status(
                conn,
                order_id,
                status="unknown",
                reject_reason=result.reject_reason or "order_unconfirmed",
                venue_order_id=result.venue_order_id,
            )
            unresolved.append(order_id)
            conn.commit()
            continue
        fills = conn.execute(
            "SELECT COUNT(*)::int AS n FROM exec_fills WHERE order_id = %s", (order_id,)
        ).fetchone()
        if fills and int(fills["n"]) > 0:
            # Already recorded partially by an older process; require manual review.
            unresolved.append(order_id)
            conn.commit()
            continue
        if result.status == "rejected":
            repos.update_exec_order_status(
                conn,
                order_id,
                status="rejected",
                reject_reason=result.reject_reason,
                venue_order_id=result.venue_order_id,
            )
        else:
            realized = engine._apply_fill_to_position(
                strategy=str(row["strategy"]),
                lane=str(row["lane"]),
                symbol=str(row["symbol_or_market"]),
                mode="live",
                side=row["side"],
                qty=result.qty,
                price=result.price,
                fee_usd=result.fee_usd,
                meta=_json(row.get("signal_json")),
            )
            repos.insert_exec_fill(
                conn,
                order_id=order_id,
                price=result.price,
                qty=result.qty,
                fee_usd=result.fee_usd,
                slippage_usd=result.slippage_usd,
                mode="live",
                venue_fill_id=result.venue_fill_id,
                realized_pnl_usd=realized,
            )
            repos.update_exec_order_status(
                conn,
                order_id,
                status=result.status,
                venue_order_id=result.venue_order_id,
                filled_qty=result.qty,
                fill_model=result.fill_model or None,
                venue_detail=(result.raw or {}).get("venue_detail"),
            )
        conn.commit()
    return unresolved


def compare_account(
    *,
    baseline: dict[str, float],
    balances: dict[str, float],
    orders: list[dict[str, Any]],
    fills: list[dict[str, Any]],
    positions: list[dict[str, Any]],
    trades: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Compare the live ledger, stored positions and exchange account."""
    issues: list[dict[str, Any]] = []
    expected = {k.upper(): float(v) for k, v in baseline.items()}
    derived: dict[tuple[str, str], float] = defaultdict(float)
    local: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)

    def change(asset: str, amount: float) -> None:
        expected[asset] = expected.get(asset, 0.0) + amount

    for f in fills:
        symbol = str(f["symbol_or_market"])
        base, quote = BinanceLiveAdapter._base_quote(BinanceLiveAdapter._market_symbol(symbol))
        qty = float(f["qty"])
        side = str(f["side"])
        detail = _json(f.get("venue_detail"))
        derived[(str(f["strategy"]), symbol)] += qty if side == "buy" else -qty
        venue_id = str(f.get("venue_order_id") or "")
        local[(symbol, venue_id)].append(f)
        if not detail:
            issues.append({"kind": "missing_fill_detail", "order_id": f.get("order_id")})
            continue
        gross = float(detail["gross_qty"])
        cost = float(detail["quote_cost"])
        sign = 1.0 if side == "buy" else -1.0
        change(base, sign * gross)
        change(quote, -sign * cost)
        for asset, fee in (detail.get("fees") or {}).items():
            change(str(asset).upper(), -float(fee))

    stored: dict[tuple[str, str], float] = defaultdict(float)
    for p in positions:
        stored[(str(p["strategy"]), str(p["symbol_or_market"]))] += float(p["qty"])
    for key in sorted(set(derived) | set(stored)):
        if not _close(derived.get(key, 0.0), stored.get(key, 0.0)):
            issues.append(
                {
                    "kind": "position_ledger_mismatch",
                    "strategy": key[0],
                    "symbol": key[1],
                    "ledger": derived.get(key, 0.0),
                    "position": stored.get(key, 0.0),
                }
            )

    # Check every asset present at baseline or affected by trading, plus new holdings.
    assets = set(expected) | {k for k, v in balances.items() if abs(v) > 0}
    for asset in sorted(assets):
        want = expected.get(asset, 0.0)
        have = float(balances.get(asset, 0.0))
        tolerance = 0.01 if asset in {"USDT", "USDC", "FDUSD"} else 1e-8
        if not _close(want, have, tolerance):
            issues.append(
                {
                    "kind": "balance_mismatch",
                    "asset": asset,
                    "expected": want,
                    "exchange": have,
                }
            )

    remote: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for symbol, rows in trades.items():
        for t in rows:
            remote[(symbol, str(t.get("order") or ""))].append(t)
    for key2 in sorted(set(local) | set(remote)):
        lf = local.get(key2, [])
        rt = remote.get(key2, [])
        symbol = key2[0]
        base, _quote = BinanceLiveAdapter._base_quote(
            BinanceLiveAdapter._market_symbol(symbol)
        )
        if not lf or not rt:
            issues.append(
                {
                    "kind": "fill_mismatch",
                    "symbol": symbol,
                    "venue_order_id": key2[1],
                    "ledger_fills": len(lf),
                    "exchange_trades": len(rt),
                }
            )
            continue
        local_gross = sum(float(_json(f.get("venue_detail")).get("gross_qty") or 0) for f in lf)
        remote_gross = sum(float(t.get("amount") or 0) for t in rt)
        local_cost = sum(float(_json(f.get("venue_detail")).get("quote_cost") or 0) for f in lf)
        remote_cost = sum(
            float(t["cost"])
            if t.get("cost") is not None
            else float(t.get("price") or 0) * float(t.get("amount") or 0)
            for t in rt
        )
        local_fees: dict[str, float] = defaultdict(float)
        remote_fees: dict[str, float] = defaultdict(float)
        for f in lf:
            for asset, fee in (_json(f.get("venue_detail")).get("fees") or {}).items():
                local_fees[str(asset).upper()] += float(fee)
        for t in rt:
            for fee_row in _collect_fees(t):
                remote_fees[str(fee_row.get("currency") or "").upper()] += float(
                    fee_row.get("cost") or 0
                )
        fee_bad = any(
            not _close(local_fees.get(a, 0.0), remote_fees.get(a, 0.0))
            for a in set(local_fees) | set(remote_fees)
        )
        sides = {str(f["side"]) for f in lf} | {str(t.get("side")) for t in rt}
        if (
            not _close(local_gross, remote_gross)
            or not _close(local_cost, remote_cost, 0.01)
            or fee_bad
            or len(sides) != 1
        ):
            issues.append(
                {
                    "kind": "fill_mismatch",
                    "symbol": symbol,
                    "asset": base,
                    "venue_order_id": key2[1],
                    "ledger_qty": local_gross,
                    "exchange_qty": remote_gross,
                }
            )

    filled_orders = {int(f["order_id"]) for f in fills if f.get("order_id") is not None}
    for o in orders:
        if o["status"] in ("filled", "partial") and int(o["id"]) not in filled_orders:
            issues.append({"kind": "order_without_fill", "order_id": int(o["id"])})
    return issues


_FETCH_FAILURES: dict[str, datetime] = {}
_FETCH_ALERTED: set[str] = set()
FETCH_ALERT_AFTER = timedelta(minutes=15)


def _retry_read(call: Callable[[], Any]) -> Any:
    delay = 0.2
    last: Exception | None = None
    for attempt in range(3):
        try:
            return call()
        except Exception as exc:  # noqa: BLE001 — retried reads only
            last = exc
            if attempt == 2:
                break
            time.sleep(delay)
            delay *= 2
    assert last is not None
    raise last


def _pause_for_fetch(
    strategy: str, adapter: BinanceLiveAdapter, error: Exception
) -> ReconcileResult:
    now = datetime.now(UTC)
    started = _FETCH_FAILURES.setdefault(strategy, now)
    if now - started >= FETCH_ALERT_AFTER and strategy not in _FETCH_ALERTED:
        from fathom.exec.safety import alert

        alert(
            adapter.settings,
            f"Fathom paused {strategy}: exchange reads failed for 15 minutes.",
        )
        _FETCH_ALERTED.add(strategy)
    return ReconcileResult(False, "fetch_failed", {"error": str(error)})


def reconcile_live_crypto(
    conn: psycopg.Connection,
    *,
    strategy: str,
    adapter: BinanceLiveAdapter,
) -> ReconcileResult:
    """Reconcile live orders, fills, positions and account balances; halt on mismatch."""
    from fathom.exec.safety import halt_and_alert

    def fail(reason: str, details: dict[str, Any], halt_reason: str | None = None):
        halt_and_alert(
            conn,
            adapter.settings,
            repos,
            strategy,
            halt_reason or reason,
            details,
        )
        return ReconcileResult(False, reason, details)

    try:
        unresolved = resolve_unknown_orders(conn, strategy=strategy, adapter=adapter)
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        return fail("order_recovery_failed", {"error": str(exc)})
    if unresolved:
        return fail(
            "unresolved_live_order",
            {"orders": unresolved},
            halt_reason="stale_pending_live_order",
        )

    try:
        open_orders = _retry_read(adapter.fetch_open_orders)
    except Exception as exc:  # noqa: BLE001
        return _pause_for_fetch(strategy, adapter, exc)

    pending = repos.count_exec_orders(
        conn, strategy=strategy, mode="live", statuses=("pending", "submitted", "unknown")
    )
    # IOC orders must never remain open on the exchange.
    if open_orders:
        return fail(
            "orphan_venue_orders",
            {"venue_open": len(open_orders), "ledger_pending": pending},
            halt_reason="reconcile_orphan_venue_orders",
        )

    try:
        balances = _retry_read(adapter.fetch_balances)
        orders = list(
            conn.execute(
                """
                SELECT * FROM exec_orders
                WHERE mode = 'live' AND lane = 'CRYPTO'
                ORDER BY id
                """
            ).fetchall()
        )
        baseline_row = conn.execute(
            "SELECT balances, created_at FROM exec_live_baseline WHERE id = 1"
        ).fetchone()
        if baseline_row is None:
            if any(o["status"] in ("filled", "partial", "pending", "submitted", "unknown")
                   for o in orders):
                return fail("missing_balance_baseline", {})
            conn.execute(
                """
                INSERT INTO exec_live_baseline (id, balances)
                VALUES (1, %s::jsonb)
                ON CONFLICT (id) DO NOTHING
                """,
                (json.dumps(balances),),
            )
            conn.commit()
            baseline_row = conn.execute(
                "SELECT balances, created_at FROM exec_live_baseline WHERE id = 1"
            ).fetchone()
        assert baseline_row is not None
        baseline = {k: float(v) for k, v in _json(baseline_row["balances"]).items()}
        fills = list(
            conn.execute(
                """
                SELECT f.id, f.order_id, f.price, f.qty, f.fee_usd,
                       COALESCE(f.strategy, o.strategy) AS strategy,
                       COALESCE(f.symbol_or_market, o.symbol_or_market) AS symbol_or_market,
                       COALESCE(f.side, o.side) AS side,
                       o.venue_order_id, o.venue_detail
                FROM exec_fills f
                LEFT JOIN exec_orders o ON o.id = f.order_id
                WHERE f.mode = 'live' AND COALESCE(f.lane, o.lane) = 'CRYPTO'
                ORDER BY f.id
                """
            ).fetchall()
        )
        positions = list(
            conn.execute(
                "SELECT * FROM exec_positions WHERE mode = 'live' AND lane = 'CRYPTO'"
            ).fetchall()
        )
        symbols = set(adapter.settings.paper_symbol_list)
        symbols.update(str(o["symbol_or_market"]) for o in orders)
        symbols.update(str(p["symbol_or_market"]) for p in positions)
        since_ms = int(baseline_row["created_at"].timestamp() * 1000)
        trades = {
            s: _retry_read(lambda s=s: adapter.fetch_trades(s, since_ms)) for s in sorted(symbols)
        }
        issues = compare_account(
            baseline=baseline,
            balances=balances,
            orders=orders,
            fills=fills,
            positions=positions,
            trades=trades,
        )
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        return _pause_for_fetch(strategy, adapter, exc)

    _FETCH_FAILURES.pop(strategy, None)
    _FETCH_ALERTED.discard(strategy)

    if issues:
        return fail(
            "account_mismatch",
            {"issues": issues},
            halt_reason="reconcile_account_mismatch",
        )
    return ReconcileResult(
        True,
        "ok",
        {"venue_open": len(open_orders), "ledger_pending": pending, "fills": len(fills)},
    )
