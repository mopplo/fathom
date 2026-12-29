from __future__ import annotations

import json
import time

import httpx
import pytest

from exec_fakes import FakeConn, FakeRepos
from fathom.core.config import Settings
from fathom.core.fees import polymarket_fee, polymarket_fee_rate
from fathom.exec.engine import ExecutionEngine
from fathom.exec.quotes import QuoteProvider
from fathom.exec.types import Signal

pytestmark = pytest.mark.real_quotes


def _engine(handler):
    settings = Settings.model_validate({})
    client = httpx.Client(transport=httpx.MockTransport(handler))
    fake = FakeRepos()
    engine = ExecutionEngine(
        FakeConn(),
        settings,
        store=fake,
        quotes=QuoteProvider(settings, client),  # type: ignore[arg-type]
    )
    return engine, fake


def _crypto(side="buy", key="k1"):
    return Signal(
        strategy="crypto_tsmom_daily",
        lane="CRYPTO",
        venue="cex_spot",
        symbol_or_market="BTCUSDT",
        target="long" if side == "buy" else "flat",
        side=side,
        price=49306.84,
        qty=0.0002,
        notional_usd=10.0,
        signal_key=key,
    )


def test_crypto_fills_at_current_book_not_previous_close():
    def handler(req):
        assert req.url.path == "/api/v3/depth"
        return httpx.Response(200, json={"bids": [["48324", "2"]], "asks": [["48325", "2"]]})

    engine, fake = _engine(handler)
    result = engine.process_signal(_crypto())
    assert result["status"] == "filled"
    assert result["price"] == 48325
    assert result["qty"] == pytest.approx(0.00020 * (1 - 0.001))
    snap = fake.orders[-1]["quote_snapshot"]
    assert snap["quote"]["source"] == "binance_depth"
    assert snap["signal_price"] == 49306.84
    assert snap["quote"]["age_s"] < 30

    from dataclasses import replace

    held = fake.positions[("crypto_tsmom_daily", "BTCUSDT", "paper")]["qty"]
    sell = replace(_crypto("sell", "k2"), qty=held, notional_usd=held * 49306.84)
    sold = engine.process_signal(sell)
    assert sold["status"] == "filled"
    assert sold["price"] == pytest.approx(48324)


def test_missing_or_stale_quote_never_fills_and_can_retry():
    state = {"mode": "error"}

    def handler(req):
        if state["mode"] == "error":
            return httpx.Response(503)
        if state["mode"] == "empty":
            return httpx.Response(200, json={"bids": [], "asks": []})
        headers = {}
        if state["mode"] == "stale":
            from email.utils import formatdate

            headers["date"] = formatdate(time.time() - 120, usegmt=True)
        return httpx.Response(
            200, json={"bids": [["100", "2"]], "asks": [["100.1", "2"]]}, headers=headers
        )

    engine, fake = _engine(handler)
    for mode in ("error", "empty", "stale"):
        state["mode"] = mode
        assert engine.process_signal(_crypto())["status"] == "rejected"
        assert not fake.fills
    state["mode"] = "ok"
    assert engine.process_signal(_crypto())["status"] == "filled"


def _pred_handler(age=0.0, asks=None, fees=True):
    def handler(req):
        if req.url.path == "/markets":
            return httpx.Response(
                200,
                json=[
                    {
                        "conditionId": "0xabc123456789",
                        "clobTokenIds": json.dumps(["yes-token", "no-token"]),
                        "feesEnabled": fees,
                        "feeSchedule": {"rate": 0.05, "exponent": 1} if fees else None,
                    }
                ],
            )
        assert req.url.path == "/book"
        assert req.url.params["token_id"] == "yes-token"
        return httpx.Response(
            200,
            json={
                "timestamp": str(int((time.time() - age) * 1000)),
                "bids": [{"price": "0.49", "size": "100"}],
                "asks": asks
                or [
                    {"price": "0.51", "size": "100"},
                    {"price": "0.50", "size": "10"},
                ],
            },
        )

    return handler


def _pred():
    return Signal(
        strategy="pred_edge_paper",
        lane="PRED",
        venue="polymarket",
        symbol_or_market="0xabc123456789",
        target="yes",
        side="buy",
        price=0.40,
        qty=25,
        notional_usd=10,
        signal_key="pred1",
        meta={"p": 0.75},
    )


def test_pred_walks_current_asks_and_charges_market_fee():
    engine, fake = _engine(_pred_handler())
    result = engine.process_signal(_pred())
    assert result["status"] == "filled"
    fill = fake.fills[-1]
    assert fill["price"] > 0.50
    assert fill["price"] * fill["qty"] == pytest.approx(10)
    second = (10 - 5) / 0.51
    assert fill["qty"] == pytest.approx(10 + second)
    expected = polymarket_fee(10, 0.50, 0.05) + polymarket_fee(second, 0.51, 0.05)
    assert fill["fee_usd"] == pytest.approx(expected)


def test_pred_rejects_stale_book_and_lost_edge():
    engine, fake = _engine(_pred_handler(age=60))
    assert engine.process_signal(_pred())["reason"] == "stale_quote"
    assert not fake.fills

    engine, fake = _engine(_pred_handler(asks=[{"price": "0.70", "size": "100"}]))
    assert engine.process_signal(_pred())["status"] == "rejected"
    assert not fake.fills


def test_polymarket_fee_parsing():
    assert polymarket_fee(100, 0.5, 0.05) == pytest.approx(1.25)
    assert polymarket_fee_rate({"feesEnabled": False}) == 0
    assert polymarket_fee_rate({"feesEnabled": True, "feeSchedule": {"rate": 0.01}}) == 0.01
    assert polymarket_fee_rate({}) is None
