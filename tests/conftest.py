from __future__ import annotations

import time
from decimal import Decimal
from types import SimpleNamespace

import pytest

from fathom.exec import engine as engine_mod
from fathom.exec import market_rules
from fathom.exec.quotes import Quote


def pytest_configure(config):
    config.addinivalue_line("markers", "real_quotes: use the real quote provider")


@pytest.fixture(autouse=True)
def offline_market_rules(monkeypatch):
    """Serve fixed Binance spot filters; CI runners cannot reach api.binance.com."""

    def no_network(*args, **kwargs):
        raise AssertionError("tests must not fetch Binance exchange rules over the network")

    rules = {
        symbol: market_rules.MarketRules(
            step=Decimal(step), min_qty=Decimal(step), min_notional=Decimal("5")
        )
        for symbol, step in (("BTCUSDT", "0.00001"), ("ETHUSDT", "0.0001"))
    }
    monkeypatch.setattr(market_rules, "_CACHE", rules)
    monkeypatch.setattr(market_rules, "httpx", SimpleNamespace(Client=no_network))


@pytest.fixture(autouse=True)
def offline_quotes(request, monkeypatch):
    """Keep engine tests offline by serving a book around each test signal."""
    if request.node.get_closest_marker("real_quotes"):
        return
    original = engine_mod.price_intent

    class OfflineQuotes:
        def __init__(self, settings):
            self.settings = settings

        def fetch(self, lane, venue, symbol):
            return Quote(bids=[[1, 1]], asks=[[1, 1]], captured_at=time.time(), source="test")

    def price_intent(intent, quote, settings):
        price = float(intent.limit_price)
        book = intent.meta.get("book")
        if isinstance(book, dict):
            bids = [list(x) for x in book.get("bids") or []]
            asks = [list(x) for x in book.get("asks") or []]
        else:
            bids = [[price, 1e9]]
            asks = [[price, 1e9]]
        q = Quote(
            bids=bids,
            asks=asks,
            captured_at=time.time(),
            source="test",
            fee_rate=0.0 if intent.lane == "PRED" else None,
        )
        return original(intent, q, settings)

    monkeypatch.setattr(engine_mod, "QuoteProvider", OfflineQuotes)
    monkeypatch.setattr(engine_mod, "price_intent", price_intent)
