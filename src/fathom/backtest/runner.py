from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from fathom.backtest.report import BacktestReport, build_report
from fathom.exec.fill_sim import simulate_fill
from fathom.exec.order_manager import order_from_target
from fathom.exec.types import ExecControls, PositionView
from fathom.ledger.positions import FillLot, derive_positions
from fathom.portfolio.risk import check as risk_check
from fathom.portfolio.sizer import SizerConfig, size_probability, size_target_weight
from fathom.strategy.base import Strategy
from fathom.strategy.context import EmptyFeatures, StrategyContext
from fathom.strategy.replay import ReplayMarketData


@dataclass
class BacktestResult:
    fills: list[FillLot] = field(default_factory=list)
    equity: list[float] = field(default_factory=list)
    report: BacktestReport | None = None


def _controls(symbol: str, bankroll: float) -> ExecControls:
    return ExecControls(
        strategy="backtest",
        lane="CRYPTO",
        mode="paper",
        halted=False,
        halt_reason="",
        daily_loss_limit_usd=bankroll,
        max_order_usd=bankroll,
        max_open_positions=20,
        bankroll_usd=bankroll,
        symbol_whitelist=(symbol,),
        cooldown_seconds=0,
    )


def run_backtest(
    strategy: Strategy,
    data: ReplayMarketData,
    *,
    start: datetime,
    end: datetime,
    step: timedelta,
    symbols: list[str],
    interval: str,
    bankroll_usd: float = 100.0,
    fee_rate: float = 0.0,
    slippage_bps: float = 0.0,
    sizer: SizerConfig | None = None,
    outcomes: list[tuple[float, int]] | None = None,
) -> BacktestResult:
    """Replay one strategy. Sizing, risk, fills, and positions are the live implementations."""
    config = sizer or SizerConfig(sleeve_usd=bankroll_usd, bankroll_usd=bankroll_usd)
    fills: list[FillLot] = []
    equity: list[float] = []
    notionals: list[float] = []
    round_trips: list[float] = []
    now = start
    realized_so_far = 0.0
    while now <= end:
        data.set_now(now)
        ctx = StrategyContext(
            now=now,
            data=data,
            positions={},
            features=EmptyFeatures(),
        )
        views = strategy.on_tick(ctx)
        derived = derive_positions(fills)
        for view in views:
            symbol = str(view.meta.get("symbol") or view.instrument.split(":")[-1])
            key = (strategy.name, symbol, "paper")
            pos = derived.get(key)
            held = pos.qty if pos else 0.0
            price = float(view.meta.get("price") or 0.0)
            if view.kind == "target_weight":
                if price <= 0:
                    closes = data.closes(symbol, interval, 1, now)
                    price = closes[-1] if closes else 0.0
                target = size_target_weight(
                    view,
                    price=price,
                    volatility=view.meta.get("volatility"),
                    sleeve_usd=config.sleeve_usd,
                    vol_target=config.vol_target,
                )
            elif view.kind == "probability":
                decision = size_probability(
                    view, config=config, open_exposure_usd=0.0
                )
                target = decision.target
                if target is None:
                    continue
                price = target.limit_price
            else:
                continue
            intent = order_from_target(
                target,
                held,
                strategy=strategy.name,
                lane=strategy.lane,
                venue="backtest",
                symbol=symbol,
                mode="paper",
                signal_key=f"{symbol}:{now.isoformat()}:{view.value}",
            )
            if intent is None:
                continue
            positions = []
            if pos and pos.qty > 0:
                positions.append(
                    PositionView(
                        strategy.name,
                        symbol,
                        "paper",
                        pos.side,
                        pos.qty,
                        pos.avg_price,
                        pos.realized_pnl_usd,
                    )
                )
            decision = risk_check(
                intent,
                controls=_controls(symbol, bankroll_usd),
                positions=positions,
                today_pnl=0.0,
            )
            if not decision.ok:
                continue
            sim = simulate_fill(
                side=intent.side,
                qty=intent.qty,
                limit_price=intent.limit_price,
                fee_rate=fee_rate,
                slippage_bps=slippage_bps,
            )
            if sim.status not in ("filled", "partial") or sim.qty <= 0:
                continue
            before = pos.realized_pnl_usd if pos else 0.0
            fills.append(
                FillLot(
                    strategy=strategy.name,
                    lane=strategy.lane,
                    symbol=symbol,
                    mode="paper",
                    side=intent.side,
                    qty=sim.qty,
                    price=sim.price,
                    fee_usd=sim.fee_usd,
                )
            )
            derived = derive_positions(fills)
            after = derived[key].realized_pnl_usd
            if intent.side == "sell":
                round_trips.append(after - before)
            realized_so_far = after
            notionals.append(sim.price * sim.qty)
        mtm = 0.0
        for (strat, symbol, _mode), pos in derive_positions(fills).items():
            if strat != strategy.name or pos.qty <= 0:
                continue
            closes = data.closes(symbol, interval, 1, now)
            if closes:
                mtm += pos.qty * closes[-1]
        cost = _open_cost(derive_positions(fills), strategy.name)
        equity.append(bankroll_usd + realized_so_far + mtm - cost)
        now += step

    seconds = step.total_seconds()
    periods = (365 * 24 * 3600 / seconds) if seconds else 0.0
    result = BacktestResult(fills=fills, equity=equity)
    result.report = build_report(
        equity=equity,
        pnl=realized_so_far,
        notionals=notionals,
        round_trip_pnls=round_trips,
        periods_per_year=periods,
        outcomes=outcomes,
    )
    return result


def _open_cost(derived: dict[Any, Any], strategy_name: str) -> float:
    cost = 0.0
    for (strat, _symbol, _mode), pos in derived.items():
        if strat == strategy_name and pos.qty > 0:
            cost += pos.qty * pos.avg_price
    return cost
