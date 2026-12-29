from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from fathom.backtest.report import build_report, max_drawdown, sharpe_ratio
from fathom.exec.costs import apply_fill_costs
from fathom.exec.market_rules import rules_for
from fathom.exec.strategies.tsmom import CryptoTsmomStrategy, blend_components, normalize_components
from fathom.ledger.positions import FillLot
from fathom.strategy.marketdata import Bar

VALIDATION_START = datetime(2017, 8, 17, tzinfo=UTC)
RECENT_START = datetime(2022, 1, 1, tzinfo=UTC)


@dataclass
class TrendResult:
    fills: list[FillLot] = field(default_factory=list)
    equity: list[float] = field(default_factory=list)
    benchmark_equity: list[float] = field(default_factory=list)
    report: Any = None
    times: list[datetime] = field(default_factory=list)
    symbol_pnl: dict[str, float] = field(default_factory=dict)
    closes: int = 0


def _aware(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def run_trend_backtest(
    strategy: CryptoTsmomStrategy,
    bars: dict[str, list[Bar]],
    *,
    start: datetime,
    end: datetime,
    symbols: list[str],
    bankroll_usd: float,
    sleeve_usd: float,
    fee_rate: float,
    slippage_bps: float,
) -> TrendResult:
    """Decide after each daily close and execute at the following day's open."""
    start, end = _aware(start), _aware(end)
    series = {s: sorted(bars.get(s, []), key=lambda b: _aware(b.open_time)) for s in symbols}
    index = {s: {_aware(b.open_time): i for i, b in enumerate(series[s])} for s in symbols}
    closes = {s: [b.close for b in series[s]] for s in symbols}
    close_times = {s: [_aware(b.close_time) for b in series[s]] for s in symbols}
    days = sorted(
        {
            _aware(b.open_time)
            for s in symbols
            for b in series[s]
            if start <= _aware(b.open_time) and _aware(b.close_time) <= end + timedelta(seconds=1)
        }
    )
    state = {s: {"qty": 0.0, "avg": 0.0, "realized": 0.0, "components": {}} for s in symbols}
    last_close: dict[str, float] = {}
    bench: dict[str, float] = {}
    result = TrendResult()
    notionals: list[float] = []
    round_trips: list[float] = []
    cash = bankroll_usd
    limit = max(strategy.lookback, strategy.vol_window) + 5
    alloc = bankroll_usd / len(symbols) if symbols else 0.0

    for day in days:
        for s in symbols:
            i = index[s].get(day)
            if i is None:
                continue
            bar = series[s][i]
            if bar.open is None or bar.open <= 0:
                raise ValueError(
                    f"missing open price for {s} at {day.date()}; use --public-data "
                    "or backfill daily open prices"
                )
            n = bisect_right(close_times[s], day)
            history = closes[s][max(0, n - limit) : n]
            st = state[s]
            held = float(st["qty"])
            if s not in bench:
                bench[s] = alloc * (1.0 - fee_rate) / (bar.open * (1 + slippage_bps / 10_000))
            rules = rules_for(s)
            sig = strategy.signal(
                s,
                history,
                {"qty": held, "trend_components": st["components"]},
                sleeve_usd=sleeve_usd,
                now=day,
                rules=rules,
            )
            if sig is not None:
                fill, _, _ = apply_fill_costs(
                    side=sig.side,
                    price=float(bar.open),
                    qty=1.0,
                    fee_rate=fee_rate,
                    slippage_bps=slippage_bps,
                )
                if sig.side == "buy":
                    qty = float(sig.notional_usd or 0.0) / fill
                    affordable = max(0.0, cash) / fill
                    qty = rules.floor_qty(min(qty, affordable))
                else:
                    qty = rules.floor_qty(min(held, float(sig.qty or 0.0)))
                if qty > 1e-15 and rules.tradable(qty, fill):
                    fee = fill * qty * fee_rate
                    if sig.side == "buy":
                        received = qty * (1.0 - fee_rate)
                        new_qty = held + received
                        st["avg"] = (held * float(st["avg"]) + received * fill) / new_qty
                        pnl = -fee
                        cash -= fill * qty
                    else:
                        new_qty = max(0.0, held - qty)
                        pnl = (fill - float(st["avg"])) * qty - fee
                        cash += fill * qty - fee
                    st["qty"] = new_qty
                    st["realized"] = float(st["realized"]) + pnl
                    closed = sig.side == "sell" and (
                        new_qty <= 1e-12 or not rules.tradable(new_qty, fill)
                    )
                    decision_qty = 0.0 if closed or new_qty <= 0 else new_qty
                    before = normalize_components(st["components"], held, strategy.lookbacks)
                    st["components"] = blend_components(
                        before,
                        dict(sig.meta["trend_target"]),
                        decision_qty,
                        rules=rules,
                        price=fill,
                    )
                    if sig.side == "sell":
                        round_trips.append(pnl)
                        if closed:
                            result.closes += 1
                            # Dust stays in equity, but the next signal treats the symbol as flat.
                            if new_qty > 0:
                                st["components"] = {str(lb): 0.0 for lb in strategy.lookbacks}
                    result.fills.append(
                        FillLot(
                            strategy=strategy.name,
                            lane="CRYPTO",
                            symbol=s,
                            mode="paper",
                            side=sig.side,
                            qty=qty,
                            price=fill,
                            fee_usd=fee,
                        )
                    )
                    notionals.append(fill * qty)
            last_close[s] = float(bar.close)

        mtm = sum(float(state[s]["qty"]) * last_close.get(s, 0.0) for s in symbols)
        result.equity.append(cash + mtm)
        result.times.append(day)
        result.benchmark_equity.append(
            sum(
                bench[s] * last_close[s] if s in bench and s in last_close else alloc
                for s in symbols
            )
        )

    for s in symbols:
        st = state[s]
        result.symbol_pnl[s] = float(st["realized"]) + float(st["qty"]) * (
            last_close.get(s, 0.0) - float(st["avg"])
        )
    pnl = result.equity[-1] - bankroll_usd if result.equity else 0.0
    result.report = build_report(
        equity=[bankroll_usd, *result.equity],
        pnl=pnl,
        notionals=notionals,
        round_trip_pnls=round_trips,
        periods_per_year=365.0,
        benchmark_equity=[bankroll_usd, *result.benchmark_equity],
        bankroll_usd=bankroll_usd,
    )
    return result


def capital_drawdown(equity: list[float], bankroll: float) -> float:
    """Largest drop below the starting capital, as a fraction of that capital."""
    if bankroll <= 0 or not equity:
        return 0.0
    trough = min(equity)
    return max(0.0, (bankroll - trough) / bankroll)


def stop_hit_rate(
    equity: list[float], *, bankroll: float, stop: float, horizon: int = 365
) -> float:
    """Share of historical start dates that lose `stop` of starting capital within a year."""
    if bankroll <= 0 or len(equity) <= horizon:
        return 0.0
    hits = 0
    windows = 0
    limit = -stop * bankroll
    for start in range(0, len(equity) - horizon, 5):
        windows += 1
        base = equity[start]
        if any(equity[i] - base <= limit for i in range(start + 1, start + horizon + 1)):
            hits += 1
    return hits / windows if windows else 0.0


def validate_trend(
    strategy_factory: Any,
    bars: dict[str, list[Bar]],
    *,
    start: datetime,
    end: datetime,
    symbols: list[str],
    sleeve_usd: float,
    fee_rate: float,
    slippage_bps: float,
) -> dict[str, Any]:
    """Run the predeclared validation. Thresholds are fixed before looking at results."""

    def run(syms: list[str], begin: datetime, finish: datetime, cost: float = 1.0) -> TrendResult:
        return run_trend_backtest(
            strategy_factory(syms),
            bars,
            start=begin,
            end=finish,
            symbols=syms,
            bankroll_usd=sleeve_usd * len(syms),
            sleeve_usd=sleeve_usd,
            fee_rate=fee_rate * cost,
            slippage_bps=slippage_bps * cost,
        )

    def summary(r: TrendResult) -> dict[str, Any]:
        d = r.report.as_dict()
        d["full_closes"] = r.closes
        d["symbol_pnl"] = r.symbol_pnl
        bankroll = sleeve_usd * max(1, len(r.symbol_pnl))
        curve = [bankroll, *r.equity]
        d["capital_drawdown"] = capital_drawdown(curve, bankroll)
        d["stop_hit_rate_1y"] = stop_hit_rate(curve, bankroll=bankroll, stop=0.20)
        d["drawdown_basis"] = "equity_peak"
        return d

    full = run(symbols, start, end)
    doubled = run(symbols, start, end, 2.0)
    recent = run(symbols, max(start, RECENT_START), end)
    early = run(symbols, start, min(end, RECENT_START - timedelta(milliseconds=1)))
    individual = {s: run([s], start, end) for s in symbols}

    yearly: dict[str, Any] = {}
    previous = sleeve_usd * len(symbols)
    for year in sorted({t.year for t in full.times}):
        values = [e for t, e in zip(full.times, full.equity, strict=True) if t.year == year]
        curve = [previous, *values]
        yearly[str(year)] = {
            "return": values[-1] / previous - 1.0 if previous else 0.0,
            "sharpe": sharpe_ratio(curve, periods_per_year=365.0),
            "max_drawdown": max_drawdown(curve),
        }
        previous = values[-1]

    checks = {
        "full_history": start <= VALIDATION_START + timedelta(days=14),
        "full_positive": full.report.pnl > 0,
        "double_cost_positive": doubled.report.pnl > 0,
        "recent_sharpe": recent.report.sharpe > 0.5,
        "max_drawdown": full.report.max_drawdown <= 0.25,
        "each_symbol_positive": all(r.report.pnl > 0 for r in individual.values()),
    }
    return {
        "validation": "trend_v2",
        "passed": all(checks.values()),
        "checks": checks,
        "full": summary(full),
        "double_cost": summary(doubled),
        "before_2022": summary(early),
        "since_2022": summary(recent),
        "symbols": {s: summary(r) for s, r in individual.items()},
        "yearly": yearly,
    }
