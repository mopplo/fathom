from __future__ import annotations

import json
import logging
import math
import statistics
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import psycopg

from fathom.core.config import Settings
from fathom.db import repos
from fathom.exec.costs import apply_fill_costs
from fathom.strategy.registry import find_spec

logger = logging.getLogger("fathom.exec.live_gate")

MIN_PAPER_DAYS = 30
MIN_FULL_CLOSES = 5
MAX_MEDIAN_DEVIATION = 0.002
VALIDATION_START = datetime(2017, 8, 17, tzinfo=UTC)


@dataclass(frozen=True)
class LiveGateResult:
    allow: bool
    reason: str


def _dict(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        value = json.loads(value)
    return dict(value) if isinstance(value, dict) else {}


def _num(value: Any) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return math.nan
    return n if math.isfinite(n) else math.nan


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def backtest_passed(row: dict[str, Any] | None, spec: Any, settings: Settings) -> bool:
    if not row:
        return False
    params = _dict(row.get("params"))
    report = _dict(row.get("report"))
    v = _dict(report.get("validation"))
    if params.get("segment") != "full" or v.get("validation") != "trend_v2":
        return False
    if v.get("passed") is not True:
        return False
    if str(row.get("strategy_version") or "") != spec.version:
        return False
    symbols = list(settings.paper_symbol_list)
    if sorted(params.get("symbols") or []) != sorted(symbols) or params.get("interval") != "1d":
        return False
    start = row.get("started_at")
    if not isinstance(start, datetime):
        return False
    if (_aware(start) - VALIDATION_START).total_seconds() > 14 * 86400:
        return False
    full = _dict(v.get("full"))
    doubled = _dict(v.get("double_cost"))
    recent = _dict(v.get("since_2022"))
    individual = _dict(v.get("symbols"))
    return bool(
        _num(full.get("pnl")) > 0
        and _num(doubled.get("pnl")) > 0
        and _num(recent.get("sharpe")) > 0.5
        and 0 <= _num(full.get("max_drawdown")) <= 0.25
        and symbols
        and all(_num(_dict(individual.get(s)).get("pnl")) > 0 for s in symbols)
    )


def paper_metrics(
    fills: list[dict[str, Any]], *, slippage_bps: float, now: datetime
) -> dict[str, Any]:
    holdings: dict[str, float] = {}
    closed = 0
    deviations: list[float] = []
    missing = 0
    pending = 0
    for f in fills:
        symbol = str(f["symbol_or_market"])
        side = str(f["side"])
        qty = float(f["qty"])
        held = holdings.get(symbol, 0.0)
        price = _num(f.get("price"))
        if side == "buy":
            holdings[symbol] = held + qty
        elif side == "sell" and held > 0:
            left = held - qty
            flat = left <= max(1e-10, held * 1e-8)
            if not flat and price > 0:
                try:
                    from fathom.exec.market_rules import rules_for

                    flat = not rules_for(symbol).tradable(max(left, 0.0), price)
                except Exception:
                    flat = False
            if flat:
                closed += 1
                holdings[symbol] = 0.0
            else:
                holdings[symbol] = left
        opening = _num(f.get("open"))
        if opening > 0 and price > 0 and side in ("buy", "sell"):
            expected, _, _ = apply_fill_costs(
                side=side,  # type: ignore[arg-type]
                price=opening,
                qty=1.0,
                fee_rate=0.0,
                slippage_bps=slippage_bps,
            )
            deviations.append(abs(price - expected) / expected)
        elif _aware(f["created_at"]).astimezone(UTC).date() == now.astimezone(UTC).date():
            pending += 1
        else:
            missing += 1
    return {
        "closed": closed,
        "fills": len(fills),
        "deviation_samples": len(deviations),
        "missing_references": missing,
        "pending_references": pending,
        "median_deviation": statistics.median(deviations) if deviations else None,
    }


def evaluate_live_readiness(
    conn: psycopg.Connection,
    *,
    strategy: str,
    settings: Settings,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Evaluate evidence independently of the switches that enable live trading."""
    now = now or datetime.now(UTC)
    spec = find_spec(strategy)
    control = spec.control if spec else strategy
    min_days = max(MIN_PAPER_DAYS, int(settings.exec_live_min_paper_days))
    min_closes = max(MIN_FULL_CLOSES, int(settings.exec_live_min_closed_trades))
    base: dict[str, Any] = {
        "strategy": control,
        "ready": False,
        "collecting": False,
        "reason": "",
        "message": "",
        "days": 0,
        "closed": 0,
        "min_days": min_days,
        "min_closed": min_closes,
        "median_deviation": None,
        "max_median_deviation": MAX_MEDIAN_DEVIATION,
        "backtest_id": None,
        "checks": [],
        "evaluated_at": now.isoformat(),
    }
    if spec is None:
        return {**base, "reason": "unknown_strategy", "message": "Unknown strategy"}
    if spec.control != "crypto_tsmom_daily":
        message = (
            "Exit only; closing existing paper positions"
            if spec.control == "cex_ma_paper"
            else "Research only; live trading is unavailable for this strategy"
        )
        return {**base, "reason": "strategy_not_eligible", "message": message}

    try:
        with conn.transaction():
            bt = conn.execute(
                """
                SELECT id, strategy_version, started_at, finished_at, params, report
                FROM backtest_runs
                WHERE strategy = ANY(%s)
                  AND params ->> 'segment' = 'full'
                  AND report ? 'validation'
                ORDER BY id DESC
                LIMIT 1
                """,
                (list({spec.name, spec.control}),),
            ).fetchone()
            epoch = conn.execute(
                "SELECT started_at FROM exec_paper_epochs WHERE strategy = %s",
                (spec.control,),
            ).fetchone()
            started = epoch["started_at"] if epoch else None
            fills: list[dict[str, Any]] = []
            if started is not None:
                fills = list(
                    conn.execute(
                        """
                        SELECT f.id, f.price, f.qty, f.created_at,
                               o.side, o.symbol_or_market,
                               COALESCE(d.open, h.open) AS open
                        FROM exec_fills f
                        JOIN exec_orders o ON o.id = f.order_id
                        LEFT JOIN kline_history d
                          ON d.instrument = o.symbol_or_market AND d.interval = '1d'
                         AND d.open_time =
                             date_trunc('day', f.created_at AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
                        LEFT JOIN kline_history h
                          ON h.instrument = o.symbol_or_market AND h.interval = '1h'
                         AND h.open_time =
                             date_trunc('day', f.created_at AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
                        WHERE o.strategy = %s AND o.mode = 'paper' AND f.mode = 'paper'
                          AND f.created_at >= %s
                          AND COALESCE(o.data_flag, '') = ''
                        ORDER BY f.created_at, f.id
                        """,
                        (spec.control, started),
                    ).fetchall()
                )
    except Exception:
        logger.exception("live readiness evaluation failed for %s", control)
        return {
            **base,
            "reason": "evaluation_unavailable",
            "message": "Live readiness data unavailable",
        }

    metrics = paper_metrics(fills, slippage_bps=settings.paper_slippage_bps, now=now)
    elapsed = (now - _aware(started)).total_seconds() / 86400 if started is not None else 0.0
    days = max(0, int(math.floor(elapsed)))
    bt_ok = backtest_passed(dict(bt) if bt else None, spec, settings)
    deviation = metrics["median_deviation"]
    deviation_ok = (
        deviation is not None
        and metrics["missing_references"] == 0
        and deviation <= MAX_MEDIAN_DEVIATION + 1e-12
    )
    deviation_text = "unavailable" if deviation is None else f"{deviation * 100:.3f}%"
    checks = [
        {
            "id": "backtest",
            "ok": bt_ok,
            "label": "Full-history backtest validation",
            "value": "passed" if bt_ok else "missing or failed",
        },
        {
            "id": "paper_days",
            "ok": elapsed >= min_days,
            "label": "Paper trading days",
            "value": f"{days}/{min_days}",
        },
        {
            "id": "full_closes",
            "ok": metrics["closed"] >= min_closes,
            "label": "Full paper closes",
            "value": f"{metrics['closed']}/{min_closes}",
        },
        {
            "id": "execution_deviation",
            "ok": deviation_ok,
            "label": "Median execution deviation ≤ 0.2%",
            "value": deviation_text,
        },
    ]
    ready = all(c["ok"] for c in checks)
    reasons = {
        "backtest": "backtest_validation_required",
        "paper_days": "insufficient_paper_days",
        "full_closes": "insufficient_paper_closes",
        "execution_deviation": "execution_deviation",
    }
    failed = next((c for c in checks if not c["ok"]), None)
    collecting = not ready and (
        elapsed < min_days or metrics["closed"] < min_closes
    ) and (bt_ok or bt is None)
    if ready:
        message = (
            f"All live checks passed: {days} paper days, {metrics['closed']} full closes, "
            f"median deviation {deviation_text}; review before live trading"
        )
    else:
        parts = [
            "Backtest passed" if bt_ok else "Full backtest validation required",
            f"Paper {days}/{min_days} days",
            f"{metrics['closed']}/{min_closes} full closes",
            f"median deviation {deviation_text}",
        ]
        message = "; ".join(parts)
    return {
        **base,
        **metrics,
        "ready": ready,
        "collecting": bool(collecting),
        "reason": "ok" if failed is None else reasons[str(failed["id"])],
        "message": message,
        "days": days,
        "backtest_id": int(bt["id"]) if bt else None,
        "checks": checks,
    }


def publish_live_readiness(
    conn: psycopg.Connection, *, strategy: str, settings: Settings
) -> dict[str, Any]:
    result = evaluate_live_readiness(conn, strategy=strategy, settings=settings)
    spec = find_spec(strategy)
    control = spec.control if spec else strategy
    controls = repos.get_exec_controls(conn, control) or {}
    result["live_enabled"] = bool(settings.exec_live_enabled)
    result["db_mode"] = str(controls.get("mode") or "paper")
    result["allow"] = bool(
        result["ready"] and settings.exec_live_enabled and controls.get("mode") == "live"
    )
    conn.execute(
        """
        INSERT INTO exec_live_gates (strategy, result, updated_at)
        VALUES (%s, %s::jsonb, NOW())
        ON CONFLICT (strategy) DO UPDATE
        SET result = EXCLUDED.result, updated_at = NOW()
        """,
        (control, json.dumps(result)),
    )
    conn.commit()
    return result


def check_live_gate(
    conn: psycopg.Connection,
    *,
    strategy: str,
    settings: Settings,
    db_mode: str,
    report: dict | None = None,
    side: str | None = None,
) -> LiveGateResult:
    if not settings.exec_live_enabled:
        return LiveGateResult(False, "exec_live_enabled_false")
    if db_mode != "live":
        return LiveGateResult(False, "db_mode_not_live")
    spec = find_spec(strategy)
    if spec is None:
        return LiveGateResult(False, "unknown_strategy")
    if spec.control != "crypto_tsmom_daily":
        return LiveGateResult(False, "strategy_not_eligible")

    result = evaluate_live_readiness(conn, strategy=strategy, settings=settings)
    if result["ready"]:
        return LiveGateResult(True, "ok")
    if side == "sell":
        # Existing live holdings must remain closable if new evidence fails the gate.
        return LiveGateResult(True, "reduce_only")
    return LiveGateResult(False, str(result["reason"]))


def main() -> None:
    from fathom.core.config import get_settings
    from fathom.db.connection import connection

    settings = get_settings()
    with connection(settings) as conn:
        result = publish_live_readiness(
            conn, strategy="crypto_tsmom_daily", settings=settings
        )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
