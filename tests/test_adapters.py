import json
from pathlib import Path

import pytest

from fathom.adapters.cex_spot import CexSpotAdapter
from fathom.adapters.polymarket import PolymarketAdapter

FIXTURES = Path(__file__).parent / "fixtures" / "polymarket_markets.json"


def test_polymarket_list_and_snapshot():
    payload = json.loads(FIXTURES.read_text())
    adapter = PolymarketAdapter(markets_payload=payload)
    markets = adapter.list_markets()
    assert len(markets) == 3
    snap = adapter.snapshot("cond-good")
    assert snap.yes_price == 0.42
    book = adapter.orderbook("cond-good")
    assert book is not None
    assert book.spread == pytest.approx(0.02)
    res = adapter.resolution("cond-resolved")
    assert res is not None
    assert res.outcome == "yes"


def test_cex_klines_fixture():
    klines = {
        "BTCUSDT": [[0, "0", "0", "0", "100", "0"] for _ in range(5)]
        + [[0, "0", "0", "0", "110", "0"]],
    }
    adapter = CexSpotAdapter(klines_by_symbol=klines, symbols=["BTCUSDT"])
    snap = adapter.snapshot("BTCUSDT")
    assert snap.mid_price == 110.0
