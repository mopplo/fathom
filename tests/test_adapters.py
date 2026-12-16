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
    assert len(markets) == 4
    snap = adapter.snapshot("cond-good", raw=markets[0].raw)
    assert snap.yes_price == 0.42
    # Cached list payload should satisfy snapshot without path fetch
    snap2 = adapter.snapshot("cond-good")
    assert snap2.yes_price == 0.42
    book = adapter.orderbook("cond-good")
    assert book is not None
    assert book.spread == pytest.approx(0.02)
    res = adapter.resolution("cond-resolved")
    assert res is not None
    assert res.outcome == "yes"


def test_clob_book_best_prices_ignore_level_order():
    import httpx

    book = {
        "bids": [{"price": "0.01", "size": "900"}, {"price": "0.89", "size": "200"}],
        "asks": [{"price": "0.99", "size": "900"}, {"price": "0.90", "size": "100"}],
    }
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=book))
    adapter = PolymarketAdapter(client=httpx.Client(transport=transport))
    adapter._remember({"conditionId": "cond-x", "clobTokenIds": '["tok-yes","tok-no"]'})
    result = adapter.orderbook("cond-x")
    assert result is not None
    assert result.best_bid == 0.89
    assert result.best_ask == 0.90
    assert result.spread == pytest.approx(0.01)


def test_list_tradable_keeps_mid_price_only():
    payload = json.loads(FIXTURES.read_text())
    adapter = PolymarketAdapter(markets_payload=payload)
    markets = adapter.list_tradable_markets(target=10)
    ids = {m.market_id for m in markets}
    assert "cond-good" in ids
    assert "cond-mid-2" in ids
    assert "cond-cheap" not in ids
    assert "cond-resolved" not in ids


def test_list_tradable_respects_target():
    payload = json.loads(FIXTURES.read_text())
    adapter = PolymarketAdapter(markets_payload=payload)
    markets = adapter.list_tradable_markets(target=1)
    assert len(markets) == 1
    assert markets[0].market_id == "cond-good"


def test_list_tradable_paginates_http(monkeypatch):
    page0 = [
        {
            "conditionId": "cond-lottery",
            "question": "Lottery",
            "outcomePrices": '["0.01","0.99"]',
            "liquidityNum": 9000,
            "volume24hr": 9000,
            "endDate": "2099-01-01T00:00:00Z",
            "closed": False,
        },
        {
            "conditionId": "cond-mid-a",
            "question": "Mid A",
            "outcomePrices": '["0.4","0.6"]',
            "liquidityNum": 9000,
            "volume24hr": 9000,
            "endDate": "2099-01-01T00:00:00Z",
            "closed": False,
        },
    ]
    page1 = [
        {
            "conditionId": "cond-mid-b",
            "question": "Mid B",
            "outcomePrices": '["0.5","0.5"]',
            "liquidityNum": 9000,
            "volume24hr": 8000,
            "endDate": "2099-02-01T00:00:00Z",
            "closed": False,
        },
    ]
    calls: list[dict] = []

    class FakeResp:
        def __init__(self, data, status_code=200):
            self._data = data
            self.status_code = status_code

        def raise_for_status(self):
            if self.status_code >= 400:
                raise AssertionError(f"unexpected status {self.status_code}")

        def json(self):
            return self._data

    class FakeClient:
        def get(self, _url, params=None):
            calls.append(dict(params or {}))
            offset = int((params or {}).get("offset", 0))
            if offset == 0:
                return FakeResp(page0)
            if offset == 2:
                return FakeResp(page1)
            return FakeResp([])

    adapter = PolymarketAdapter()
    monkeypatch.setattr(adapter, "_http", lambda: FakeClient())
    markets = adapter.list_tradable_markets(target=2, max_pages=5, page_size=2)
    assert [m.market_id for m in markets] == ["cond-mid-a", "cond-mid-b"]
    assert len(calls) == 2
    assert calls[0]["order"] == "volume24hr"
    assert calls[0]["ascending"] == "false"


def test_condition_id_not_fetched_via_path(monkeypatch):
    payload = json.loads(FIXTURES.read_text())
    adapter = PolymarketAdapter(markets_payload=payload)
    adapter.list_markets()

    def fail_get(*_args, **_kwargs):
        raise AssertionError("HTTP should not be called when cache hits")

    monkeypatch.setattr(adapter, "_http", lambda: type("C", (), {"get": fail_get})())
    snap = adapter.snapshot("cond-good")
    assert snap.yes_price == 0.42


def test_resolution_missing_market_returns_none():
    adapter = PolymarketAdapter(markets_payload=[])
    assert adapter.resolution("0x" + "ab" * 16) is None


def test_fetch_by_condition_id_retries_closed(monkeypatch):
    calls: list[dict] = []

    class FakeResp:
        def __init__(self, data):
            self._data = data
            self.status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return self._data

    class FakeClient:
        def get(self, _url, params=None):
            calls.append(dict(params or {}))
            if (params or {}).get("closed") == "true":
                return FakeResp([{"conditionId": "0xabc", "closed": True, "outcome": "yes"}])
            return FakeResp([])

    adapter = PolymarketAdapter()
    monkeypatch.setattr(adapter, "_http", lambda: FakeClient())
    row = adapter._fetch_by_condition_id("0xabc")
    assert row["outcome"] == "yes"
    assert calls[0].get("closed") is None
    assert calls[1]["closed"] == "true"


def test_cex_klines_fixture():
    klines = {
        "BTCUSDT": [[0, "0", "0", "0", "100", "0"] for _ in range(5)]
        + [[0, "0", "0", "0", "110", "0"]],
    }
    adapter = CexSpotAdapter(klines_by_symbol=klines, symbols=["BTCUSDT"])
    snap = adapter.snapshot("BTCUSDT")
    assert snap.mid_price == 110.0
