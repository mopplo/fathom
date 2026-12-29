"""Read-only census of Polymarket neg-risk baskets. Never places orders."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from typing import Any

import httpx

from fathom.core.config import Settings, get_settings
from fathom.core.fees import CONSERVATIVE_POLYMARKET_RATE, polymarket_fee, polymarket_fee_rate
from fathom.db import repos
from fathom.db.connection import connection

logger = logging.getLogger("fathom.arb_census")

MIN_FILL_USD = 10.0
BOOK_BATCH = 50
EVENT_PAGE = 50
TIME_BUDGET_SECONDS = 300.0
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


def _open_markets(event: dict[str, Any]) -> list[dict[str, Any]]:
    markets = []
    for market in event.get("markets") or []:
        if market.get("closed") or market.get("active") is False:
            continue
        if not (market.get("conditionId") or market.get("id")):
            continue
        markets.append(market)
    return markets


def _complete(event: dict[str, Any], opened: list[dict[str, Any]]) -> bool:
    listed = event.get("markets") or []
    return (
        not event.get("negRiskAugmented")
        and len(opened) >= 2
        and len(opened) == len(listed)
        and all(isinstance(market, dict) for market in listed)
    )


def _score(
    *,
    event_key: str,
    kind: str,
    markets: list[dict[str, Any]],
    token_index: int,
    books: dict[str, dict[str, Any] | None],
) -> dict[str, Any] | None:
    legs: list[dict[str, Any]] = []
    ladders: list[list[tuple[float, float]]] = []
    for market in markets:
        tokens = _tokens(market)
        asks = _asks(books.get(tokens[token_index])) if tokens else []
        if tokens is None or not asks:
            # A NO basket still pays legs - 1 whichever subset is bought.
            if kind == "no_basket":
                continue
            return None
        ladders.append(asks)
        legs.append(
            {
                "market_id": str(market.get("conditionId") or market.get("id")),
                "token_id": tokens[token_index],
                "question": market.get("question") or "",
                "best_ask": asks[0][0],
                "depth": sum(size for _price, size in asks),
                "fee_rate": _rate(market),
                "cost": 0.0,
                "fee": 0.0,
            }
        )
    if len(legs) < 2:
        return None
    payout = 1.0 if kind == "yes_basket" else float(len(legs) - 1)
    cursor = [0] * len(legs)
    left = [ladder[0][1] for ladder in ladders]
    shares = 0.0
    while all(i < len(ladder) for i, ladder in zip(cursor, ladders, strict=True)):
        prices = [ladder[i][0] for i, ladder in zip(cursor, ladders, strict=True)]
        chunk = min(left)
        fees = [
            polymarket_fee(chunk, price, leg["fee_rate"])
            for price, leg in zip(prices, legs, strict=True)
        ]
        edge = chunk * (payout - sum(prices)) - sum(fees)
        if edge <= 0 and shares > 0:
            break
        for leg, price, fee in zip(legs, prices, fees, strict=True):
            leg["cost"] += chunk * price
            leg["fee"] += fee
        shares += chunk
        if edge <= 0:
            break
        for j, ladder in enumerate(ladders):
            left[j] -= chunk
            if left[j] <= 1e-12:
                cursor[j] += 1
                if cursor[j] < len(ladder):
                    left[j] = ladder[cursor[j]][1]
    cost = sum(leg["cost"] for leg in legs)
    total_fees = sum(leg["fee"] for leg in legs)
    profit = shares * payout - cost - total_fees
    return {
        "event_key": event_key,
        "kind": kind,
        "shares": shares,
        "cost": cost,
        "fees": total_fees,
        "profit": profit,
        "fillable_usd": cost,
        "opportunity": profit > 0 and cost >= MIN_FILL_USD,
        "legs": legs,
    }


def evaluate_event(
    event: dict[str, Any],
    books: dict[str, dict[str, Any] | None],
    kind: str | None = None,
) -> list[dict[str, Any]]:
    if not event.get("negRisk"):
        return []
    opened = _open_markets(event)
    if len(opened) < 2:
        return []
    event_key = str(event.get("id") or event.get("slug") or "")
    kinds = [kind] if kind else ["yes_basket", "no_basket"]
    rows: list[dict[str, Any]] = []
    for name in kinds:
        if name == "yes_basket" and not _complete(event, opened):
            continue
        row = _score(
            event_key=event_key,
            kind=name,
            markets=opened,
            token_index=0 if name == "yes_basket" else 1,
            books=books,
        )
        if row:
            rows.append(row)
    return rows


def scan_events(fetch_events: EventFetcher, fetch_book: BookFetcher) -> dict[str, Any]:
    events = [event for event in fetch_events() if event.get("negRisk")]
    rows: list[dict[str, Any]] = []
    for event in events:
        books: dict[str, dict[str, Any] | None] = {}
        for market in _open_markets(event):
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


def _check_deadline(deadline: float | None) -> None:
    if deadline is not None and time.monotonic() > deadline:
        raise TimeoutError("arb census exceeded its time budget")


def fetch_neg_risk_events(
    settings: Settings, client: httpx.Client, *, deadline: float | None = None
) -> list[dict[str, Any]]:
    """Gamma ignores negRisk filters, and full event pages are too large to retain."""
    events: list[dict[str, Any]] = []
    offset = 0
    while offset < 3000:
        _check_deadline(deadline)
        resp = client.get(
            f"{settings.polymarket_gamma_base}/events",
            params={
                "limit": EVENT_PAGE,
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
        for event in page:
            if isinstance(event, dict) and event.get("negRisk"):
                events.append(_slim_event(event))
        if len(page) < EVENT_PAGE:
            break
        offset += EVENT_PAGE
    return events


def fetch_books(
    settings: Settings,
    client: httpx.Client,
    tokens: list[str],
    *,
    deadline: float | None = None,
) -> dict[str, dict[str, Any] | None]:
    books: dict[str, dict[str, Any] | None] = {}
    unique = list(dict.fromkeys(tokens))
    for start in range(0, len(unique), BOOK_BATCH):
        _check_deadline(deadline)
        batch = unique[start : start + BOOK_BATCH]
        resp = client.post(
            f"{settings.polymarket_clob_base}/books",
            json=[{"token_id": token} for token in batch],
        )
        resp.raise_for_status()
        payload = resp.json()
        for book in payload if isinstance(payload, list) else []:
            if isinstance(book, dict) and book.get("asset_id"):
                books[str(book["asset_id"])] = {"asks": book.get("asks") or []}
    return books


def _quote(market: dict[str, Any], key: str) -> float | None:
    try:
        price = float(market[key])
    except (KeyError, TypeError, ValueError):
        return None
    return price if price > 0 else None


def plan_books(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pick, from quoted tops, the baskets and exact books worth fetching."""
    plan: list[dict[str, Any]] = []
    for event in events:
        opened = _open_markets(event)
        if len(opened) < 2:
            continue
        asks = [_quote(market, "bestAsk") for market in opened]
        if (
            _complete(event, opened)
            and all(ask is not None for ask in asks)
            and sum(ask or 0.0 for ask in asks) < 1.0
        ):
            tokens = [t[0] for market in opened if (t := _tokens(market))]
            if len(tokens) == len(opened):
                plan.append({"event": event, "kind": "yes_basket", "tokens": tokens})
        quoted = [
            (bid, t[1])
            for market in opened
            if (bid := _quote(market, "bestBid")) is not None and (t := _tokens(market))
        ]
        if len(quoted) >= 2 and sum(bid for bid, _ in quoted) > 1.0:
            plan.append(
                {"event": event, "kind": "no_basket", "tokens": [token for _, token in quoted]}
            )
    return plan


def score_plan(
    settings: Settings,
    client: httpx.Client,
    plan: list[dict[str, Any]],
    *,
    deadline: float | None = None,
) -> list[dict[str, Any]]:
    """Fetch one basket at a time so full order books never pile up in memory."""
    rows: list[dict[str, Any]] = []
    for item in plan:
        books = fetch_books(settings, client, item["tokens"], deadline=deadline)
        rows.extend(evaluate_event(item["event"], books, item["kind"]))
    return rows


def collect(settings: Settings, client: httpx.Client) -> dict[str, Any]:
    deadline = time.monotonic() + TIME_BUDGET_SECONDS
    events = fetch_neg_risk_events(settings, client, deadline=deadline)
    plan = plan_books(events)
    rows = score_plan(settings, client, plan, deadline=deadline)
    return {
        "events": len(events),
        "candidates": len({id(item["event"]) for item in plan}),
        "baskets": len(rows),
        "opportunities": sum(1 for row in rows if row["opportunity"]),
        "rows": rows,
    }


def run() -> int:
    settings = get_settings()
    logging.getLogger("httpx").setLevel(logging.WARNING)
    client = httpx.Client(timeout=20.0)
    try:
        with connection(settings) as conn:
            conn.execute(
                """
                UPDATE job_runs SET status = 'error', finished_at = NOW(), error = 'interrupted'
                WHERE job_name = 'arb_census' AND status = 'running'
                  AND started_at < NOW() - make_interval(secs => %s)
                """,
                (2 * TIME_BUDGET_SECONDS,),
            )
            job_id = repos.start_job_run(conn, "arb_census")
            conn.commit()
            try:
                result = collect(settings, client)
                scan_id = conn.execute(
                    """
                    INSERT INTO arb_census_scans (events, opportunities, detail)
                    VALUES (%s, %s, %s::jsonb)
                    RETURNING id
                    """,
                    (
                        result["events"],
                        result["opportunities"],
                        json.dumps(
                            {
                                "candidates": result["candidates"],
                                "baskets": result["baskets"],
                                "scoring": "profitable_depth_v2",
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
                    "events": result["events"],
                    "candidates": result["candidates"],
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
