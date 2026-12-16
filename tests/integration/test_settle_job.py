from __future__ import annotations

import json
from pathlib import Path

from fathom.adapters.polymarket import PolymarketAdapter
from fathom.db import repos
from fathom.db.connection import connect
from fathom.jobs import settle as settle_job

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "polymarket_markets.json"


def test_settle_marks_trades(test_settings):
    payload = json.loads(FIXTURES.read_text())
    adapter = PolymarketAdapter(test_settings, markets_payload=payload)
    with connect(test_settings) as conn:
        conn.execute(
            """
            INSERT INTO trades (
              venue, market_id, side, price, qty, notional_usd, fee_usd, settled,
              strategy, strategy_version
            ) VALUES (
              'polymarket', 'cond-resolved', 'yes', 0.4, 10, 4.0, 0.1, FALSE,
              'polymarket_prob', 'v0.1.0'
            )
            """
        )
        conn.commit()
        assert repos.get_open_exposure_usd(conn) == 4.0

    assert settle_job.run(adapter=adapter, settings=test_settings) == 0

    with connect(test_settings) as conn:
        trade = conn.execute("SELECT settled, pnl_usd FROM trades LIMIT 1").fetchone()
        assert trade["settled"] is True
        assert float(trade["pnl_usd"]) == 5.9
        assert repos.get_open_exposure_usd(conn) == 0.0
