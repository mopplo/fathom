from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class BacktestReport:
    pnl: float
    sharpe: float
    max_drawdown: float
    win_rate: float
    turnover: float
    trades: int
    brier: float | None = None
    log_loss: float | None = None

    def as_dict(self) -> dict:
        return {
            "pnl": self.pnl,
            "sharpe": self.sharpe,
            "max_drawdown": self.max_drawdown,
            "win_rate": self.win_rate,
            "turnover": self.turnover,
            "trades": self.trades,
            "brier": self.brier,
            "log_loss": self.log_loss,
        }


def max_drawdown(equity: list[float]) -> float:
    peak = equity[0] if equity else 0.0
    worst = 0.0
    for value in equity:
        peak = max(peak, value)
        if peak > 0:
            worst = max(worst, (peak - value) / peak)
    return worst


def sharpe_ratio(equity: list[float], *, periods_per_year: float) -> float:
    if len(equity) < 3 or periods_per_year <= 0:
        return 0.0
    returns = []
    for prev, cur in zip(equity, equity[1:], strict=False):
        if prev == 0:
            continue
        returns.append((cur - prev) / abs(prev))
    if len(returns) < 2:
        return 0.0
    mean = sum(returns) / len(returns)
    var = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
    std = math.sqrt(var)
    if std == 0:
        return 0.0
    return mean / std * math.sqrt(periods_per_year)


def probability_scores(pairs: list[tuple[float, int]]) -> tuple[float | None, float | None]:
    if not pairs:
        return None, None
    eps = 1e-6
    brier = sum((p - y) ** 2 for p, y in pairs) / len(pairs)
    loss = 0.0
    for p, y in pairs:
        clipped = min(1 - eps, max(eps, p))
        loss += -(y * math.log(clipped) + (1 - y) * math.log(1 - clipped))
    return brier, loss / len(pairs)


def build_report(
    *,
    equity: list[float],
    pnl: float,
    notionals: list[float],
    round_trip_pnls: list[float],
    periods_per_year: float,
    outcomes: list[tuple[float, int]] | None = None,
) -> BacktestReport:
    wins = [p for p in round_trip_pnls if p > 0]
    win_rate = (len(wins) / len(round_trip_pnls)) if round_trip_pnls else 0.0
    avg_equity = (sum(equity) / len(equity)) if equity else 0.0
    turnover = (sum(notionals) / avg_equity) if avg_equity else 0.0
    brier, log_loss = probability_scores(outcomes or [])
    return BacktestReport(
        pnl=pnl,
        sharpe=sharpe_ratio(equity, periods_per_year=periods_per_year),
        max_drawdown=max_drawdown(equity),
        win_rate=win_rate,
        turnover=turnover,
        trades=len(notionals),
        brier=brier,
        log_loss=log_loss,
    )
