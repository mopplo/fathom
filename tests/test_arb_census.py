from fathom.core.config import Settings
from fathom.jobs.arb_census import _slim_event, evaluate_event, fetch_neg_risk_events, scan_events


def _market(market_id: str, yes: str, no: str, *, closed: bool = False) -> dict:
    return {
        "conditionId": market_id,
        "clobTokenIds": [yes, no],
        "active": True,
        "closed": closed,
        "feesEnabled": True,
        "feeSchedule": {"rate": 0.0, "exponent": 1},
        "question": market_id,
    }


def _book(ask: float, size: float) -> dict:
    return {"asks": [{"price": str(ask), "size": str(size)}], "bids": []}


def test_complete_yes_basket_records_depth_fees_and_after_fee_profit():
    event = {
        "id": "e1",
        "negRisk": True,
        "negRiskAugmented": False,
        "markets": [_market("a", "ya", "na"), _market("b", "yb", "nb")],
    }
    books = {
        "ya": _book(0.40, 40),
        "yb": _book(0.40, 40),
        "na": _book(0.70, 40),
        "nb": _book(0.70, 40),
    }
    rows = evaluate_event(event, books)
    yes = next(row for row in rows if row["kind"] == "yes_basket")
    assert yes["shares"] == 40
    assert abs(yes["cost"] - 32.0) < 1e-9
    assert abs(yes["profit"] - 8.0) < 1e-9
    assert yes["fillable_usd"] >= 10
    assert yes["opportunity"] is True
    assert len(yes["legs"]) == 2
    assert yes["legs"][0]["depth"] == 40


def test_augmented_event_is_not_a_yes_basket_but_can_be_a_no_basket():
    event = {
        "id": "e2",
        "negRisk": True,
        "negRiskAugmented": True,
        "markets": [_market("a", "ya", "na"), _market("b", "yb", "nb")],
    }
    books = {
        "ya": _book(0.20, 50),
        "yb": _book(0.20, 50),
        "na": _book(0.30, 50),
        "nb": _book(0.30, 50),
    }
    rows = evaluate_event(event, books)
    assert all(row["kind"] != "yes_basket" for row in rows)
    no = next(row for row in rows if row["kind"] == "no_basket")
    # Two NO legs pay 1 if at most one outcome is YES. Cost 0.60 per share.
    assert abs(no["profit"] - 20.0) < 1e-9
    assert no["opportunity"] is True


def test_closed_leg_makes_the_yes_set_incomplete():
    event = {
        "id": "e3",
        "negRisk": True,
        "negRiskAugmented": False,
        "markets": [_market("a", "ya", "na"), _market("b", "yb", "nb", closed=True)],
    }
    books = {"ya": _book(0.4, 40), "yb": _book(0.4, 40), "na": _book(0.3, 40), "nb": _book(0.3, 40)}
    rows = evaluate_event(event, books)
    assert all(row["kind"] != "yes_basket" for row in rows)


def test_slim_event_drops_bulky_fields_and_keeps_basket_inputs():
    slim = _slim_event(
        {
            "id": "e1",
            "negRisk": True,
            "description": "x" * 1000,
            "markets": [
                {
                    "conditionId": "a",
                    "clobTokenIds": ["ya", "na"],
                    "bestAsk": 0.4,
                    "image": "https://example.invalid/big.png",
                }
            ],
        }
    )
    assert "description" not in slim
    assert "image" not in slim["markets"][0]
    assert slim["markets"][0]["bestAsk"] == 0.4


class _Resp:
    def __init__(self, status_code: int, payload):
        self.status_code = status_code
        self._payload = payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)

    def json(self):
        return self._payload


class _Client:
    def get(self, url, params):
        if params["offset"] == 0:
            page = [{"id": f"skip-{i}", "negRisk": False, "markets": []} for i in range(49)]
            page.append(
                {
                    "id": "keep",
                    "negRisk": True,
                    "negRiskAugmented": False,
                    "description": "drop",
                    "markets": [{"conditionId": "a", "bestAsk": 0.4}],
                }
            )
            return _Resp(200, page)
        return _Resp(422, {"error": "offset"})


def test_event_fetch_keeps_neg_risk_rows_and_stops_at_gamma_offset_limit():
    events = fetch_neg_risk_events(Settings(), _Client())
    assert [event["id"] for event in events] == ["keep"]
    assert "description" not in events[0]


def test_scan_uses_reads_only_and_does_not_place_orders():
    calls = []

    def fetch_events():
        calls.append("events")
        return [
            {
                "id": "e1",
                "negRisk": True,
                "negRiskAugmented": False,
                "markets": [_market("a", "ya", "na"), _market("b", "yb", "nb")],
            }
        ]

    def fetch_book(token_id: str):
        calls.append(token_id)
        return _book(0.45, 30)

    result = scan_events(fetch_events, fetch_book)
    assert result["events"] == 1
    assert "order" not in "".join(calls)
    assert result["rows"]
