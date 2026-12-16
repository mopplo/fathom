from datetime import UTC, datetime, timedelta

from fathom.core.models import Candidate, Market, MarketSnapshot
from fathom.db import repos
from fathom.db.connection import connect


def test_prune_keeps_referenced_snapshots(test_settings):
    with connect(test_settings) as conn:
        market = Market(
            venue="polymarket",
            market_id="m1",
            question="q",
            raw={},
        )
        repos.upsert_market(conn, market)
        old = datetime.now(UTC) - timedelta(days=10)
        snap_keep = MarketSnapshot(
            venue="polymarket",
            market_id="m1",
            yes_price=0.4,
            captured_at=old,
            raw={},
        )
        snap_drop = MarketSnapshot(
            venue="polymarket",
            market_id="m1",
            yes_price=0.5,
            captured_at=old,
            raw={},
        )
        keep_id = repos.insert_snapshot(conn, snap_keep)
        drop_id = repos.insert_snapshot(conn, snap_drop)
        cand = Candidate(
            venue="polymarket",
            market_id="m1",
            question="q",
            yes_price=0.4,
            passed_rules=["price_band"],
            strategy="polymarket_prob",
            strategy_version="v0.1.0",
        )
        repos.insert_candidate(conn, cand, keep_id)
        conn.commit()

        pruned = repos.prune_snapshots(conn, 7)
        conn.commit()
        assert pruned == 1
        still = conn.execute(
            "SELECT id FROM market_snapshots WHERE id = ANY(%s)",
            ([keep_id, drop_id],),
        ).fetchall()
        ids = {int(r["id"]) for r in still}
        assert keep_id in ids
        assert drop_id not in ids
