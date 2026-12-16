from __future__ import annotations

import logging
from dataclasses import dataclass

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
