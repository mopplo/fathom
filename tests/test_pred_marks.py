import json

import httpx
import pytest

from fathom.adapters.polymarket import PolymarketAdapter
from fathom.core.config import Settings
from fathom.ledger.mark import mark_open_positions

A = "0x" + "a" * 64
B = "0x" + "b" * 64


def run_mark(handler):
    settings = Settings.model_validate({})
    stored = []
    equity = []

    class Repo:
        def list_exec_positions(self, _conn):
            return [
                {
                    "strategy": "pred_edge_paper",
                    "lane": "PRED",
                    "symbol_or_market": mid,
                    "mode": "paper",
                    "qty": 10.0,
                    "avg_price": 0.5,
                    "realized_pnl_usd": 0.0,
                }
                for mid in (A, B)
            ]

        def insert_snapshot(self, _conn, snap):
            stored.append(snap)
            return len(stored)

        def latest_pred_prices(self, _conn, ids):
            return {mid: 0.3 for mid in ids}

        def get_exec_controls(self, _conn, _strategy):
            return {"bankroll_usd": 500.0}

        def insert_equity_snapshot(self, _conn, **kwargs):
            equity.append(kwargs)
            return 1

    client = httpx.Client(transport=httpx.MockTransport(handler))
    poly = PolymarketAdapter(settings, client=client)
    detail = mark_open_positions(None, settings, Repo(), poly_adapter=poly)
    return detail, stored, equity


def test_marks_fetch_and_store_current_polymarket_prices():
    def handler(req):
        ids = req.url.params.get_list("condition_ids")
        if req.url.params["closed"] == "false":
            return httpx.Response(
                200, json=[{"conditionId": A, "outcomePrices": json.dumps(["0", "1"])}]
            )
        return httpx.Response(
            200, json=[{"conditionId": m, "outcomePrices": json.dumps(["1", "0"])} for m in ids]
        )

    detail, stored, equity = run_mark(handler)
    assert {s.market_id: s.yes_price for s in stored} == {A: 0.0, B: 1.0}
    assert equity[0]["mtm_value"] == pytest.approx(10.0)
    assert detail["pred_stale"] == 0


def test_failed_fetch_keeps_last_valid_price_without_new_snapshot():
    detail, stored, equity = run_mark(lambda req: httpx.Response(503))
    assert stored == []
    assert equity[0]["mtm_value"] == pytest.approx(6.0)
    assert detail["pred_stale"] == 2
