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
    benchmark_equity: list[float] = field(default_factory=list)
    report: BacktestReport | None = None


def _controls(symbols: list[str], bankroll: float) -> ExecControls:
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
        symbol_whitelist=tuple(symbols),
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
    """Replay one strategy alongside an equal-weight buy-and-hold benchmark."""
    config = sizer or SizerConfig(sleeve_usd=bankroll_usd, bankroll_usd=bankroll_usd)
    from fathom.exec.strategies.tsmom import CryptoTsmomStrategy

    if isinstance(strategy, CryptoTsmomStrategy):
        from fathom.backtest.trend import run_trend_backtest

        trend = run_trend_backtest(
            strategy,
            {s: data.bars.get((s, interval), []) for s in symbols},
            start=start,
            end=end,
            symbols=symbols,
            bankroll_usd=bankroll_usd,
            sleeve_usd=config.sleeve_usd,
            fee_rate=fee_rate,
            slippage_bps=slippage_bps,
        )
        return BacktestResult(
            fills=trend.fills,
            equity=trend.equity,
            benchmark_equity=trend.benchmark_equity,
            report=trend.report,
        )
    fills: list[FillLot] = []
    equity: list[float] = []
    benchmark_equity: list[float] = []
    bench_units: dict[str, float] = {}
    alloc_per_sym = (bankroll_usd / len(symbols)) if symbols else 0.0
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
                    vol_target=config.vol_target or float(view.meta.get("vol_target") or 0.0),
                )
            elif view.kind == "probability":
                decision = size_probability(view, config=config, open_exposure_usd=0.0)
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
                controls=_controls(symbols or [symbol], bankroll_usd),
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
            notionals.append(sim.price * sim.qty)

        derived = derive_positions(fills)
        mtm = 0.0
        realized_so_far = 0.0
        for (strat, symbol, _mode), pos in derived.items():
            if strat != strategy.name:
                continue
            realized_so_far += pos.realized_pnl_usd
            if pos.qty <= 0:
                continue
            closes = data.closes(symbol, interval, 1, now)
            if closes:
                mtm += pos.qty * closes[-1]
        cost = _open_cost(derived, strategy.name)
        equity.append(bankroll_usd + realized_so_far + mtm - cost)

        if symbols:
            bench_val = 0.0
            for sym in symbols:
                closes = data.closes(sym, interval, 1, now)
                if not closes or closes[-1] <= 0:
                    bench_val += alloc_per_sym
                    continue
                px = closes[-1]
                if sym not in bench_units:
                    bench_units[sym] = (alloc_per_sym * (1.0 - fee_rate)) / px
                bench_val += bench_units[sym] * px
            benchmark_equity.append(bench_val)

        now += step

    seconds = step.total_seconds()
    periods = (365 * 24 * 3600 / seconds) if seconds else 0.0
    total_pnl = (equity[-1] - bankroll_usd) if equity else realized_so_far
    result = BacktestResult(fills=fills, equity=equity, benchmark_equity=benchmark_equity)
    result.report = build_report(
        equity=equity,
        pnl=total_pnl,
        notionals=notionals,
        round_trip_pnls=round_trips,
        periods_per_year=periods,
        benchmark_equity=benchmark_equity,
        bankroll_usd=bankroll_usd,
        outcomes=outcomes,
    )
    return result


def _open_cost(derived: dict[Any, Any], strategy_name: str) -> float:
    cost = 0.0
    for (strat, _symbol, _mode), pos in derived.items():
        if strat == strategy_name and pos.qty > 0:
            cost += pos.qty * pos.avg_price
    return cost
