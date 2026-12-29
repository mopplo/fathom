"""Read-only census of Polymarket neg-risk baskets. Never places orders."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

import httpx

from fathom.core.config import Settings, get_settings
from fathom.core.fees import CONSERVATIVE_POLYMARKET_RATE, polymarket_fee, polymarket_fee_rate
from fathom.db import repos
from fathom.db.connection import connection

logger = logging.getLogger("fathom.arb_census")

MIN_FILL_USD = 10.0
BookFetcher = Callable[[str], dict[str, Any] | None]
EventFetcher = Callable[[], list[dict[str, Any]]]


def _tokens(market: dict[str, Any]) -> tuple[str, str] | None:
    raw = market.get("clobTokenIds")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return None
    if not isinstance(raw, list) or len(raw) < 2:
        return None
    return str(raw[0]), str(raw[1])


def _asks(book: dict[str, Any] | None) -> list[tuple[float, float]]:
    levels: list[tuple[float, float]] = []
    for level in (book or {}).get("asks") or []:
        try:
            price = float(level["price"])
            size = float(level["size"])
        except (KeyError, TypeError, ValueError):
            continue
        if price > 0 and size > 0:
            levels.append((price, size))
    levels.sort(key=lambda item: item[0])
    return levels


def _rate(market: dict[str, Any]) -> float:
    rate = polymarket_fee_rate(market)
    return CONSERVATIVE_POLYMARKET_RATE if rate is None else rate


def _walk(
    asks: list[tuple[float, float]], shares: float, rate: float
) -> tuple[float, float] | None:
    left = shares
    cost = 0.0
    fee = 0.0
    for price, size in asks:
        take = min(left, size)
        cost += take * price
        fee += polymarket_fee(take, price, rate)
        left -= take
        if left <= 1e-12:
            return cost, fee
    return None


def _open_markets(event: dict[str, Any]) -> list[dict[str, Any]]:
    markets = []
    for market in event.get("markets") or []:
        if market.get("closed") or market.get("active") is False:
            continue
        if not (market.get("conditionId") or market.get("id")):
            continue
        markets.append(market)
    return markets


def _score(
    *,
    event_key: str,
    kind: str,
    markets: list[dict[str, Any]],
    token_index: int,
    payout_per_share: float,
    books: dict[str, dict[str, Any] | None],
) -> dict[str, Any] | None:
    legs = []
    depths = []
    for market in markets:
        tokens = _tokens(market)
        if tokens is None:
            return None
        token = tokens[token_index]
        asks = _asks(books.get(token))
        depth = sum(size for _price, size in asks)
        if depth <= 0:
            return None
        depths.append(depth)
        legs.append(
            {
                "market_id": str(market.get("conditionId") or market.get("id")),
                "token_id": token,
                "question": market.get("question") or "",
                "best_ask": asks[0][0],
                "depth": depth,
                "fee_rate": _rate(market),
            }
        )
    shares = min(depths)
    cost = 0.0
    fees = 0.0
    for leg in legs:
        walked = _walk(_asks(books.get(leg["token_id"])), shares, leg["fee_rate"])
        if walked is None:
            return None
        leg_cost, leg_fee = walked
        leg["cost"] = leg_cost
        leg["fee"] = leg_fee
        cost += leg_cost
        fees += leg_fee
    profit = shares * payout_per_share - cost - fees
    fillable = cost
    return {
        "event_key": event_key,
        "kind": kind,
        "shares": shares,
        "cost": cost,
        "fees": fees,
        "profit": profit,
        "fillable_usd": fillable,
        "opportunity": profit > 0 and fillable >= MIN_FILL_USD,
        "legs": legs,
    }


def evaluate_event(
    event: dict[str, Any], books: dict[str, dict[str, Any] | None]
) -> list[dict[str, Any]]:
    if not event.get("negRisk"):
        return []
    listed = list(event.get("markets") or [])
    opened = _open_markets(event)
    if len(opened) < 2:
        return []
    event_key = str(event.get("id") or event.get("slug") or "")
    rows: list[dict[str, Any]] = []
    complete = (
        not event.get("negRiskAugmented")
        and len(opened) == len(listed)
        and all(not market.get("closed") and market.get("active") is not False for market in listed)
    )
    if complete:
        yes = _score(
            event_key=event_key,
            kind="yes_basket",
            markets=opened,
            token_index=0,
            payout_per_share=1.0,
            books=books,
        )
        if yes:
            rows.append(yes)
    no = _score(
        event_key=event_key,
        kind="no_basket",
        markets=opened,
        token_index=1,
        payout_per_share=float(len(opened) - 1),
        books=books,
    )
    if no:
        rows.append(no)
    return rows


def scan_events(fetch_events: EventFetcher, fetch_book: BookFetcher) -> dict[str, Any]:
    events = [event for event in fetch_events() if event.get("negRisk")]
    rows: list[dict[str, Any]] = []
    for event in events:
        books: dict[str, dict[str, Any] | None] = {}
        for market in event.get("markets") or []:
            tokens = _tokens(market)
            if tokens is None:
                continue
            for token in tokens:
                if token not in books:
                    books[token] = fetch_book(token)
        rows.extend(evaluate_event(event, books))
    opportunities = [row for row in rows if row["opportunity"]]
    return {
        "events": len(events),
        "baskets": len(rows),
        "opportunities": len(opportunities),
        "rows": rows,
    }


_EVENT_KEYS = ("id", "slug", "negRisk", "negRiskAugmented")
_MARKET_KEYS = (
    "conditionId",
    "id",
    "clobTokenIds",
    "active",
    "closed",
    "feesEnabled",
    "feeSchedule",
    "question",
    "bestAsk",
    "bestBid",
)


def _slim_event(event: dict[str, Any]) -> dict[str, Any]:
    markets = []
    for market in event.get("markets") or []:
        if isinstance(market, dict):
            markets.append({key: market.get(key) for key in _MARKET_KEYS})
    slim = {key: event.get(key) for key in _EVENT_KEYS}
    slim["markets"] = markets
    return slim


def fetch_neg_risk_events(settings: Settings, client: httpx.Client) -> list[dict[str, Any]]:
    """Gamma ignores negRisk filters, and full event pages are too large to retain."""
    events: list[dict[str, Any]] = []
    offset = 0
    for _ in range(60):
        resp = client.get(
            f"{settings.polymarket_gamma_base}/events",
            params={
                "limit": 50,
                "offset": offset,
                "active": "true",
                "closed": "false",
            },
        )
        if resp.status_code == 422:
            break
        resp.raise_for_status()
        payload = resp.json()
        page = payload if isinstance(payload, list) else []
        if not page:
            break
        for event in page:
            if isinstance(event, dict) and event.get("negRisk"):
                events.append(_slim_event(event))
        if len(page) < 50:
            break
        offset += 50
    return events


def _candidate(event: dict[str, Any]) -> bool:
    """Use quoted tops only to decide whether a book fetch is worth doing."""
    opened = _open_markets(event)
    if len(opened) < 2:
        return False
    asks = [market.get("bestAsk") for market in opened]
    bids = [market.get("bestBid") for market in opened]
    yes_cheap = all(price is not None for price in asks) and sum(float(p) for p in asks) < 1.0
    no_cheap = all(price is not None for price in bids) and sum(float(p) for p in bids) > 1.0
    return yes_cheap or no_cheap


def run() -> int:
    from fathom.history.collect import clob_book_fetcher

    settings = get_settings()
    logging.getLogger("httpx").setLevel(logging.WARNING)
    client = httpx.Client(timeout=20.0)
    try:
        with connection(settings) as conn:
            job_id = repos.start_job_run(conn, "arb_census")
            conn.commit()
            try:
                fetch_book = clob_book_fetcher(settings, client)
                events = fetch_neg_risk_events(settings, client)
                chosen = [event for event in events if event.get("negRisk") and _candidate(event)]
                result = scan_events(lambda: chosen, fetch_book)
                result["events_seen"] = len(events)
                scan_id = conn.execute(
                    """
                    INSERT INTO arb_census_scans (events, opportunities, detail)
                    VALUES (%s, %s, %s::jsonb)
                    RETURNING id
                    """,
                    (
                        result["events_seen"],
                        result["opportunities"],
                        json.dumps(
                            {
                                "candidates": result["events"],
                                "baskets": result["baskets"],
                            }
                        ),
                    ),
                ).fetchone()
                assert scan_id is not None
                for row in result["rows"]:
                    conn.execute(
                        """
                        INSERT INTO arb_census_baskets (
                          scan_id, event_key, kind, shares, cost, fees, profit,
                          fillable_usd, opportunity, legs
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                        """,
                        (
                            int(scan_id["id"]),
                            row["event_key"],
                            row["kind"],
                            row["shares"],
                            row["cost"],
                            row["fees"],
                            row["profit"],
                            row["fillable_usd"],
                            row["opportunity"],
                            json.dumps(row["legs"]),
                        ),
                    )
                detail = {
                    "events": result["events_seen"],
                    "candidates": result["events"],
                    "opportunities": result["opportunities"],
                }
                repos.finish_job_run(conn, job_id, status="ok", detail=detail)
                conn.commit()
                logger.info("arb census done: %s", detail)
                return 0
            except Exception as exc:
                conn.rollback()
                repos.finish_job_run(conn, job_id, status="error", detail={}, error=str(exc))
                conn.commit()
                logger.exception("arb census failed")
                return 1
    finally:
        client.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    raise SystemExit(run())


if __name__ == "__main__":
    main()
