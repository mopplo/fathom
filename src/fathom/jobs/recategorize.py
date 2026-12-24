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

from fathom.adapters.categories import classify_market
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
                continue
        if not isinstance(raw, dict):
            continue
        # The stored category is the old groupItemTitle fallback, not an API value.
        payload = {**raw, "category": raw.get("category")}
        new = classify_market(payload)
        if new != (row.get("category") or ""):
            updates.append((str(row["venue"]), str(row["market_id"]), new))
    return updates


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    settings = get_settings()
    with connection(settings) as conn:
        rows = conn.execute(
            "SELECT venue, market_id, category, raw FROM markets WHERE venue = 'polymarket'"
        ).fetchall()
        updates = plan_updates(rows)
        with conn.cursor() as cur:
            cur.executemany(
                "UPDATE markets SET category = %s WHERE venue = %s AND market_id = %s",
                [(cat, venue, mid) for venue, mid, cat in updates],
            )
        conn.commit()
    logger.info("recategorized %s of %s markets", len(updates), len(rows))
    sys.exit(0)


if __name__ == "__main__":
    main()
