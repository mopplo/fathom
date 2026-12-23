from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from fathom.ledger.positions import unrealized_pnl

logger = logging.getLogger("fathom.ledger")


@dataclass(frozen=True)
class EquityPoint:
    cash: float
    mtm_value: float
    realized: float
    unrealized: float

    @property
    def equity(self) -> float:
        return self.cash + self.mtm_value


def mark_equity(
    positions: list,
    prices: dict[str, float],
    *,
    bankroll_usd: float,
    realized: float,
) -> EquityPoint:
    mtm = 0.0
    cost = 0.0
    for pos in positions:
        qty = float(pos.qty)
        if qty <= 0:
            continue
        cost += qty * float(pos.avg_price)
        px = prices.get(pos.symbol_or_market)
        if px is None:
            continue
        mtm += qty * float(px)
    unreal = unrealized_pnl(positions, prices)
    cash = bankroll_usd - cost + realized
    return EquityPoint(cash=cash, mtm_value=mtm, realized=realized, unrealized=unreal)


def record_equity_snapshot(conn, repos, *, strategy: str, mode: str, point: EquityPoint) -> bool:
    """Persist a snapshot. Returns False when the table is not migrated yet."""
    try:
        repos.insert_equity_snapshot(
            conn,
            strategy=strategy,
            mode=mode,
            cash=point.cash,
            mtm_value=point.mtm_value,
            realized=point.realized,
            unrealized=point.unrealized,
        )
        return True
    except Exception:
        logger.warning(
            "equity snapshot skipped for %s (migration not applied?)",
            strategy,
            exc_info=True,
        )
        return False


def maybe_halt_on_drawdown(
    conn,
    repos,
    *,
    strategy: str,
    today_realized: float,
    unrealized: float,
    limit_usd: float,
) -> bool:
    if today_realized + unrealized <= -abs(limit_usd):
        repos.halt_exec_strategy(conn, strategy, reason="drawdown")
        return True
    return False


def maybe_auto_resume_daily_halt(
    conn,
    repos,
    ctrl: dict,
    *,
    now: datetime | None = None,
) -> bool:
    """Clear daily_loss_limit / drawdown halts on a new UTC day (or immediately in paper)."""
    if not ctrl.get("halted"):
        return False
    reason = str(ctrl.get("halt_reason") or "")
    if reason not in {"daily_loss_limit", "drawdown"}:
        return False
    strategy = str(ctrl.get("strategy") or "")
    if not strategy:
        return False
    if str(ctrl.get("mode") or "") == "paper":
        repos.resume_exec_strategy(conn, strategy)
        return True
    ref = (now or datetime.now(UTC)).astimezone(UTC)
    day_start = ref.replace(hour=0, minute=0, second=0, microsecond=0)
    updated = ctrl.get("updated_at")
    if isinstance(updated, str):
        try:
            updated = datetime.fromisoformat(updated.replace("Z", "+00:00"))
        except ValueError:
            updated = None
    if isinstance(updated, datetime):
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=UTC)
        if updated < day_start:
            repos.resume_exec_strategy(conn, strategy)
            return True
    return False
