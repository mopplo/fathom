from __future__ import annotations

import argparse
import logging
import sys
from datetime import UTC, datetime, timedelta

from fathom.backtest.runner import run_backtest
from fathom.core.config import Settings, get_settings
from fathom.db import repos
from fathom.db.connection import connection
from fathom.exec.strategies.cex_ma import CexMaStrategy
from fathom.exec.strategies.tsmom import CryptoTsmomStrategy
from fathom.strategy.base import Strategy
from fathom.strategy.marketdata import Bar
from fathom.strategy.registry import find_spec, version_for
from fathom.strategy.replay import ReplayMarketData

SUPPORTED = {"cex_ma", "cex_ma_paper", "crypto_tsmom_daily", "tsmom"}


def _parse_dt(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _build_strategy(name: str, symbol: str, interval: str, settings: Settings) -> Strategy:
    spec = find_spec(name)
    params = spec.params if spec else {}
    if name in {"cex_ma", "cex_ma_paper"}:
        return CexMaStrategy(
            [symbol],
            fast=int(params.get("fast") or settings.paper_ma_fast),
            slow=int(params.get("slow") or settings.paper_ma_slow),
            interval=interval,
        )
    lookback = int(params.get("lookback_days") or 20)
    vol_window = int(params.get("vol_window") or lookback)
    return CryptoTsmomStrategy([symbol], lookback=lookback, vol_window=vol_window)


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(prog="fathom-backtest")
    parser.add_argument("--strategy", default="cex_ma")
    parser.add_argument("--symbol", default="BTCUSDT")
    parser.add_argument("--from", dest="start", required=True)
    parser.add_argument("--to", dest="end", required=True)
    parser.add_argument("--interval", default="1d")
    args = parser.parse_args(argv)
    if args.strategy not in SUPPORTED:
        logging.error(
            "backtest supports %s; got %s",
            ", ".join(sorted(SUPPORTED)),
            args.strategy,
        )
        sys.exit(2)

    if args.strategy in {"crypto_tsmom_daily", "tsmom"} and args.interval != "1d":
        logging.error("crypto_tsmom_daily requires --interval 1d; got %s", args.interval)
        sys.exit(2)

    settings = get_settings()
    start = _parse_dt(args.start)
    end = _parse_dt(args.end)
    with connection(settings) as conn:
        rows = repos.load_kline_history(
            conn, instrument=args.symbol, interval=args.interval, start=start, end=end
        )
        if not rows:
            logging.error(
                "no kline_history rows for %s %s (apply the history migration and load bars first)",
                args.symbol,
                args.interval,
            )
            sys.exit(2)
        bars = [
            Bar(
                open_time=row["open_time"],
                close_time=row["close_time"],
                close=float(row["close"]),
            )
            for row in rows
        ]
        strategy = _build_strategy(args.strategy, args.symbol, args.interval, settings)
        spec = find_spec(strategy.name)
        bankroll = (
            spec.sleeve_usd if (spec and spec.sleeve_usd > 0) else settings.paper_notional_usd
        )
        step = timedelta(days=1) if args.interval == "1d" else timedelta(hours=1)
        result = run_backtest(
            strategy,
            ReplayMarketData(bars={(args.symbol, args.interval): bars}),
            start=start,
            end=end,
            step=step,
            symbols=[args.symbol],
            interval=args.interval,
            bankroll_usd=bankroll,
            fee_rate=settings.paper_fee_rate,
            slippage_bps=settings.paper_slippage_bps,
        )
        report = result.report.as_dict() if result.report else {}
        saved = repos.insert_backtest_run(
            conn,
            strategy=strategy.name,
            strategy_version=version_for(strategy.name) or strategy.version,
            started_at=start,
            finished_at=end,
            params={"symbol": args.symbol, "interval": args.interval},
            report=report,
        )
        conn.commit()
    logging.info(
        "backtest %s pnl=%s bench=%s excess=%s saved=%s",
        strategy.name,
        report.get("pnl"),
        report.get("benchmark_pnl"),
        report.get("excess_pnl"),
        saved,
    )
    sys.exit(0)
