from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fathom.backtest.runner import run_backtest
from fathom.core.config import Settings, get_settings
from fathom.db import repos
from fathom.db.connection import connection
from fathom.exec.strategies.cex_ma import CexMaStrategy
from fathom.exec.strategies.tsmom import CryptoTsmomStrategy
from fathom.portfolio.sizer import SizerConfig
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


def _default_interval(name: str) -> str:
    if name in {"crypto_tsmom_daily", "tsmom"}:
        return "1d"
    spec = find_spec(name)
    return str((spec.params if spec else {}).get("interval") or "1h")


def _build_strategy(name: str, symbols: list[str], interval: str, settings: Settings) -> Strategy:
    spec = find_spec(name)
    params = spec.params if spec else {}
    if name in {"cex_ma", "cex_ma_paper"}:
        return CexMaStrategy(
            symbols,
            fast=int(params.get("fast") or settings.paper_ma_fast),
            slow=int(params.get("slow") or settings.paper_ma_slow),
            interval=interval,
        )
    return CryptoTsmomStrategy.from_params(symbols, params)


def _public_rows(settings: Settings, symbol: str, interval: str, start: datetime, end: datetime):
    from fathom.adapters.cex_spot import CexSpotAdapter
    from fathom.history.collect import INTERVAL_STEP, kline_rows

    cex = CexSpotAdapter(settings)
    out: list = []
    cursor = start
    try:
        while cursor < end:
            rows = cex.get_klines(
                symbol,
                interval=interval,
                limit=1000,
                start_time_ms=int(cursor.timestamp() * 1000),
            )
            if not rows:
                break
            for row in kline_rows(symbol, interval, rows, datetime.now(UTC)):
                if start <= row["close_time"] <= end:
                    out.append(row)
            nxt = datetime.fromtimestamp(int(rows[-1][0]) / 1000, UTC) + INTERVAL_STEP[interval]
            if nxt <= cursor:
                break
            cursor = nxt
    finally:
        cex.close()
    return out


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(prog="fathom-backtest")
    parser.add_argument(
        "--strategy",
        default="cex_ma",
        help="Strategy name, or comma-separated names to compare on the same period and symbols",
    )
    parser.add_argument(
        "--symbol",
        default=None,
        help="Comma-separated symbols (default: PAPER_SYMBOLS, the same list exec trades)",
    )
    parser.add_argument("--from", dest="start", required=True)
    parser.add_argument("--to", dest="end", required=True)
    parser.add_argument("--interval", default=None, help="Default: the strategy's own interval")
    parser.add_argument(
        "--split",
        default=None,
        help="Also run in-sample [from, split) and out-of-sample [split, to]",
    )
    parser.add_argument(
        "--public-data",
        action="store_true",
        help="Download bars from Binance public market data instead of the database",
    )
    parser.add_argument(
        "--no-save", action="store_true", help="Do not write results to the database"
    )
    parser.add_argument("--output", default=None, help="Write results to a JSON file")
    parser.add_argument(
        "--validate",
        action="store_true",
        help="Run the predeclared trend validation and attach it to the full-period report",
    )
    args = parser.parse_args(argv)
    names = [n.strip() for n in args.strategy.split(",") if n.strip()]
    if not names or any(n not in SUPPORTED for n in names):
        logging.error(
            "backtest supports %s; got %s",
            ", ".join(sorted(SUPPORTED)),
            args.strategy,
        )
        sys.exit(2)

    settings = get_settings()
    symbols = (
        [s.strip().upper() for s in args.symbol.split(",") if s.strip()]
        if args.symbol
        else list(settings.paper_symbol_list)
    )
    start = _parse_dt(args.start)
    end = _parse_dt(args.end)
    split = _parse_dt(args.split) if args.split else None
    if end <= start or (split is not None and not start < split < end):
        parser.error("require --from < --split < --to")

    output: list[dict] = []

    def execute(conn) -> None:
        for name in names:
            interval = args.interval or _default_interval(name)
            if name in {"crypto_tsmom_daily", "tsmom"} and interval != "1d":
                logging.error("crypto_tsmom_daily requires --interval 1d; got %s", interval)
                sys.exit(2)
            step = timedelta(days=1) if interval == "1d" else timedelta(hours=1)
            # Warm-up bars let indicators start ready at the beginning of each period.
            warm_start = start - step * 70
            bars: dict[tuple[str, str], list[Bar]] = {}
            for symbol in symbols:
                if args.public_data:
                    rows = _public_rows(settings, symbol, interval, warm_start, end)
                else:
                    rows = repos.load_kline_history(
                        conn, instrument=symbol, interval=interval, start=warm_start, end=end
                    )
                if not any(row["close_time"] >= start for row in rows):
                    logging.error(
                        "no kline_history rows for %s %s (run fathom-history --backfill-days N)",
                        symbol,
                        interval,
                    )
                    sys.exit(2)
                bars[(symbol, interval)] = [
                    Bar(
                        open_time=row["open_time"],
                        close_time=row["close_time"],
                        close=float(row["close"]),
                        open=float(row["open"]) if row.get("open") is not None else None,
                    )
                    for row in rows
                ]
            periods = []
            if split is not None:
                periods.append(("in_sample", start, split - step))
                periods.append(("out_of_sample", split, end))
            # Save the full period last so it is the latest run.
            periods.append(("full", start, end))
            for segment, seg_start, seg_end in periods:
                strategy = _build_strategy(name, symbols, interval, settings)
                spec = find_spec(strategy.name)
                sleeve = (
                    spec.sleeve_usd
                    if (spec and spec.sleeve_usd > 0)
                    else settings.paper_notional_usd
                )
                # Exec sizes every symbol against the full sleeve: one sleeve per symbol.
                bankroll = sleeve * len(symbols)
                result = run_backtest(
                    strategy,
                    ReplayMarketData(bars=bars),
                    start=seg_start,
                    end=seg_end,
                    step=step,
                    symbols=symbols,
                    interval=interval,
                    bankroll_usd=bankroll,
                    sizer=SizerConfig(sleeve_usd=sleeve, bankroll_usd=bankroll),
                    fee_rate=settings.paper_fee_rate,
                    slippage_bps=settings.paper_slippage_bps,
                )
                report = result.report.as_dict() if result.report else {}
                if (
                    args.validate
                    and segment == "full"
                    and isinstance(strategy, CryptoTsmomStrategy)
                ):
                    from fathom.backtest.trend import validate_trend

                    validation = validate_trend(
                        lambda syms: _build_strategy("crypto_tsmom_daily", syms, "1d", settings),
                        {s: bars[(s, interval)] for s in symbols},
                        start=start,
                        end=end,
                        symbols=symbols,
                        sleeve_usd=sleeve,
                        fee_rate=settings.paper_fee_rate,
                        slippage_bps=settings.paper_slippage_bps,
                    )
                    report["validation"] = validation
                    logging.info(
                        "trend validation passed=%s checks=%s",
                        validation["passed"],
                        validation["checks"],
                    )
                params = {
                    "symbols": symbols,
                    "interval": interval,
                    "sleeve_usd": sleeve,
                    "bankroll_usd": bankroll,
                    "segment": segment,
                    "fee_rate": settings.paper_fee_rate,
                    "slippage_bps": settings.paper_slippage_bps,
                    "data_source": "binance_public" if args.public_data else "kline_history",
                }
                version = version_for(strategy.name) or strategy.version
                saved = None
                if conn is not None and not args.no_save:
                    saved = repos.insert_backtest_run(
                        conn,
                        strategy=strategy.name,
                        strategy_version=version,
                        started_at=seg_start,
                        finished_at=seg_end,
                        params=params,
                        report=report,
                    )
                output.append(
                    {
                        "strategy": strategy.name,
                        "strategy_version": version,
                        "started_at": seg_start.isoformat(),
                        "finished_at": seg_end.isoformat(),
                        "params": params,
                        "report": report,
                    }
                )
                logging.info(
                    "backtest %s [%s] pnl=%s bench=%s excess=%s saved=%s",
                    strategy.name,
                    segment,
                    report.get("pnl"),
                    report.get("benchmark_pnl"),
                    report.get("excess_pnl"),
                    saved,
                )

    if args.public_data and args.no_save:
        execute(None)
    else:
        with connection(settings) as conn:
            execute(conn)
            conn.commit()
    if args.output:
        Path(args.output).write_text(json.dumps(output, indent=2) + "\n")
    sys.exit(0)
