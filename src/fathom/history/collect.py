from __future__ import annotations

import argparse
import json
import logging
import sys
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from fathom.adapters.cex_spot import CexSpotAdapter
from fathom.core.config import Settings, get_settings
from fathom.db import repos
from fathom.db.connection import connection

logger = logging.getLogger("fathom.history")

INTERVAL_STEP = {"1h": timedelta(hours=1), "1d": timedelta(days=1)}
BINANCE_MAX_LIMIT = 1000

BookFetcher = Callable[[str], dict[str, Any] | None]


def _from_ms(value: Any) -> datetime:
    return datetime.fromtimestamp(int(value) / 1000, UTC)


def floor_minute(ts: datetime) -> datetime:
    return ts.replace(second=0, microsecond=0)


def kline_rows(
    symbol: str, interval: str, rows: Iterable[list[Any]], now: datetime
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows:
        if len(row) < 7:
            continue
        close_time = _from_ms(row[6])
        if close_time > now:
            continue
        out.append(
            {
                "instrument": symbol,
                "interval": interval,
                "open_time": _from_ms(row[0]),
                "close_time": close_time,
                "close": float(row[4]),
                "open": float(row[1]),
            }
        )
    return out


def _levels(raw: Any, *, best_high: bool, depth: int) -> list[list[float]]:
    levels: list[list[float]] = []
    for level in raw or []:
        try:
            price = float(level["price"])
            size = float(level["size"])
        except (KeyError, TypeError, ValueError):
            continue
        if size > 0:
            levels.append([price, size])
    levels.sort(key=lambda level: level[0], reverse=best_high)
    return levels[:depth]


def book_quote_row(
    instrument: str, raw: dict[str, Any], ts: datetime, *, depth: int = 10
) -> dict[str, Any] | None:
    bids = _levels(raw.get("bids"), best_high=True, depth=depth)
    asks = _levels(raw.get("asks"), best_high=False, depth=depth)
    if not bids and not asks:
        return None
    bid = bids[0][0] if bids else None
    ask = asks[0][0] if asks else None
    mid = (bid + ask) / 2 if bid is not None and ask is not None else None
    return {
        "instrument": instrument,
        "ts": floor_minute(ts),
        "bid": bid,
        "ask": ask,
        "mid": mid,
        "book": {"bids": bids, "asks": asks},
    }


def yes_token_id(raw: dict[str, Any]) -> str | None:
    tokens = raw.get("clobTokenIds")
    if isinstance(tokens, str):
        try:
            tokens = json.loads(tokens)
        except json.JSONDecodeError:
            return None
    if isinstance(tokens, list) and tokens:
        return str(tokens[0])
    return None


def collect_klines(
    conn: Any,
    store: Any,
    cex: CexSpotAdapter,
    symbols: list[str],
    intervals: Iterable[str],
    *,
    now: datetime,
    backfill_days: int = 0,
) -> int:
    written = 0
    for symbol in symbols:
        for interval in intervals:
            step = INTERVAL_STEP[interval]
            if backfill_days <= 0:
                rows = cex.get_klines(symbol, interval=interval, limit=BINANCE_MAX_LIMIT)
                written += store.insert_kline_history(conn, kline_rows(symbol, interval, rows, now))
                continue
            cursor = now - timedelta(days=backfill_days)
            while cursor < now:
                start_ms = int(cursor.timestamp() * 1000)
                rows = cex.get_klines(
                    symbol, interval=interval, limit=BINANCE_MAX_LIMIT, start_time_ms=start_ms
                )
                if not rows:
                    break
                written += store.insert_kline_history(conn, kline_rows(symbol, interval, rows, now))
                next_cursor = _from_ms(rows[-1][0]) + step
                if next_cursor <= cursor:
                    break
                cursor = next_cursor
    return written


def collect_quotes(
    conn: Any,
    store: Any,
    fetch_book: BookFetcher,
    *,
    now: datetime,
    hours: int,
    limit: int,
) -> tuple[int, int]:
    rows: list[dict[str, Any]] = []
    skipped = 0
    for market in store.list_recent_pred_markets(conn, hours=hours, limit=limit):
        raw = market.get("raw") or {}
        token = yes_token_id(raw if isinstance(raw, dict) else {})
        if not token:
            skipped += 1
            continue
        try:
            book = fetch_book(token)
        except Exception:
            logger.warning("book fetch failed for %s", market["market_id"], exc_info=True)
            skipped += 1
            continue
        row = book_quote_row(f"polymarket:{market['market_id']}", book or {}, now)
        if row is None:
            skipped += 1
            continue
        row["book"]["token_id"] = token
        rows.append(row)
    return store.insert_quote_history(conn, rows), skipped


def run_history(
    conn: Any,
    settings: Settings,
    *,
    cex: CexSpotAdapter,
    fetch_book: BookFetcher,
    store: Any = repos,
    intervals: Iterable[str] = ("1h", "1d"),
    now: datetime | None = None,
    backfill_days: int = 0,
    market_hours: int = 24,
    market_limit: int = 60,
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    detail: dict[str, Any] = {"klines": 0, "quotes": 0, "skipped_markets": 0, "errors": []}
    try:
        detail["klines"] = collect_klines(
            conn,
            store,
            cex,
            settings.paper_symbol_list,
            intervals,
            now=now,
            backfill_days=backfill_days,
        )
        conn.commit()
    except Exception as exc:
        conn.rollback()
        logger.exception("kline history failed")
        detail["errors"].append(f"klines: {exc}")
    try:
        detail["quotes"], detail["skipped_markets"] = collect_quotes(
            conn, store, fetch_book, now=now, hours=market_hours, limit=market_limit
        )
        conn.commit()
    except Exception as exc:
        conn.rollback()
        logger.exception("quote history failed")
        detail["errors"].append(f"quotes: {exc}")
    return detail


def clob_book_fetcher(settings: Settings, client: httpx.Client) -> BookFetcher:
    def fetch(token_id: str) -> dict[str, Any] | None:
        resp = client.get(f"{settings.polymarket_clob_base}/book", params={"token_id": token_id})
        if resp.status_code in {404, 422}:
            return None
        resp.raise_for_status()
        data = resp.json()
        return data if isinstance(data, dict) else None

    return fetch


def main(argv: list[str] | None = None) -> None:
    from fathom.jobs.periodic import run_history as collect_latest
    from fathom.jobs.periodic import run_periodic

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="fathom-history")
    parser.add_argument("--backfill-days", type=int, default=0)
    parser.add_argument("--market-limit", type=int, default=60)
    parser.add_argument(
        "--if-due",
        action="store_true",
        help="Skip if history was collected within the last 15 minutes",
    )
    args = parser.parse_args(argv)

    def collect() -> int:
        if args.backfill_days == 0 and args.market_limit == 60:
            return collect_latest()
        settings = get_settings()
        cex = CexSpotAdapter(settings)
        client = httpx.Client(timeout=20.0)
        try:
            with connection(settings) as conn:
                job_id = repos.start_job_run(conn, "history")
                conn.commit()
                detail = run_history(
                    conn,
                    settings,
                    cex=cex,
                    fetch_book=clob_book_fetcher(settings, client),
                    backfill_days=args.backfill_days,
                    market_limit=args.market_limit,
                )
                status = "error" if detail["errors"] else "ok"
                repos.finish_job_run(
                    conn,
                    job_id,
                    status=status,
                    detail=detail,
                    error="; ".join(detail["errors"]) or None,
                )
                conn.commit()
        finally:
            client.close()
            cex.close()
        logger.info("history done: %s", detail)
        return 1 if detail["errors"] else 0

    sys.exit(run_periodic("history", collect, force=not args.if_due or args.backfill_days > 0))


if __name__ == "__main__":
    main()
