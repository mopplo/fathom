from __future__ import annotations

import argparse
import logging
import sys
from datetime import UTC, datetime, timedelta

from fathom.backtest.runner import run_backtest
from fathom.core.config import get_settings
from fathom.db import repos
from fathom.db.connection import connection
from fathom.exec.strategies.cex_ma import CexMaStrategy
from fathom.strategy.marketdata import Bar
from fathom.strategy.replay import ReplayMarketData


def _parse_dt(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(prog="fathom-backtest")
    parser.add_argument("--strategy", default="cex_ma")
    parser.add_argument("--symbol", default="BTCUSDT")
    parser.add_argument("--from", dest="start", required=True)
    parser.add_argument("--to", dest="end", required=True)
    parser.add_argument("--interval", default="1d")
    args = parser.parse_args(argv)
    if args.strategy != "cex_ma":
        logging.error("backtest currently runs cex_ma; got %s", args.strategy)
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
        strategy = CexMaStrategy(
            [args.symbol],
            fast=settings.paper_ma_fast,
            slow=settings.paper_ma_slow,
            interval=args.interval,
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
            bankroll_usd=settings.paper_notional_usd,
        )
        report = result.report.as_dict() if result.report else {}
        saved = repos.insert_backtest_run(
            conn,
            strategy=strategy.name,
            strategy_version=strategy.version,
            started_at=start,
            finished_at=end,
            params={"symbol": args.symbol, "interval": args.interval},
            report=report,
        )
        conn.commit()
    logging.info("backtest %s pnl=%s saved=%s", strategy.name, report.get("pnl"), saved)
    sys.exit(0)
