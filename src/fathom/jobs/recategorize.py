"""One-off backfill: recompute `markets.category` from the stored Gamma payload.

Scan keeps refreshing categories for markets it lists, but settled markets are the ones
calibration uses, and they are no longer listed. Run `fathom-recategorize` once after
deploying the classifier.
"""

from __future__ import annotations

import json
import logging
import sys
from collections.abc import Iterable
from typing import Any

from fathom.adapters.categories import CATEGORIES, classify_market
from fathom.core.config import get_settings
from fathom.db.connection import connection

logger = logging.getLogger("fathom.recategorize")


def plan_updates(rows: Iterable[dict[str, Any]]) -> list[tuple[str, str, str]]:
    """Return (venue, market_id, new_category) for rows whose category would change."""
    updates: list[tuple[str, str, str]] = []
    for row in rows:
        raw = row.get("raw")
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except json.JSONDecodeError:
                raw = {}
        if not isinstance(raw, dict):
            raw = {}
        # The stored category may be the old groupItemTitle fallback, not an API value.
        payload = {**raw, "category": raw.get("category")}
        if not payload.get("question") and row.get("question"):
            payload["question"] = row["question"]
        new = classify_market(payload)
        if new not in CATEGORIES:
            new = "other"
        if new != (row.get("category") or ""):
            updates.append((str(row["venue"]), str(row["market_id"]), new))
    return updates


def recategorize(conn: Any) -> tuple[int, int]:
    rows = conn.execute(
        "SELECT venue, market_id, question, category, raw FROM markets WHERE venue = 'polymarket'"
    ).fetchall()
    updates = plan_updates(rows)
    with conn.cursor() as cur:
        if updates:
            cur.executemany(
                "UPDATE markets SET category = %s WHERE venue = %s AND market_id = %s",
                [(cat, venue, mid) for venue, mid, cat in updates],
            )
        cur.execute(
            """
            UPDATE candidates c
            SET category = m.category
            FROM markets m
            WHERE c.venue = m.venue AND c.market_id = m.market_id
              AND m.venue = 'polymarket' AND m.category IS NOT NULL
              AND c.category IS DISTINCT FROM m.category
            """
        )
        cur.execute(
            """
            UPDATE candidates SET category = 'other'
            WHERE venue = 'polymarket' AND category IS NOT NULL
              AND NOT (category = ANY(%s))
            """,
            (sorted(CATEGORIES),),
        )
    return len(updates), len(rows)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    settings = get_settings()
    with connection(settings) as conn:
        changed, total = recategorize(conn)
        conn.commit()
    logger.info("recategorized %s of %s markets", changed, total)
    sys.exit(0)


if __name__ == "__main__":
    main()
