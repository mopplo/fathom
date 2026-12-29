from fathom.core.config import Settings
from fathom.jobs.arb_census import (
    BOOK_BATCH,
    EVENT_PAGE,
    _slim_event,
    evaluate_event,
    fetch_books,
    fetch_neg_risk_events,
    plan_books,
    scan_events,
)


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
            page = [
                {"id": f"skip-{i}", "negRisk": False, "markets": []} for i in range(EVENT_PAGE - 1)
            ]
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


def _levels(*levels: tuple[float, float]) -> dict:
    return {"asks": [{"price": str(p), "size": str(s)} for p, s in levels], "bids": []}


def test_profit_counts_only_the_depth_that_is_still_profitable():
    event = {
        "id": "e4",
        "negRisk": True,
        "markets": [_market("a", "ya", "na"), _market("b", "yb", "nb")],
    }
    books = {
        "ya": _levels((0.40, 50), (0.90, 10_000)),
        "yb": _levels((0.40, 30), (0.50, 100)),
    }
    yes = next(row for row in evaluate_event(event, books) if row["kind"] == "yes_basket")
    # 30 shares at 0.80 and 20 at 0.90; the next level costs 1.40.
    assert yes["shares"] == 50
    assert abs(yes["cost"] - 42.0) < 1e-9
    assert abs(yes["profit"] - 8.0) < 1e-9
    assert abs(yes["fillable_usd"] - 42.0) < 1e-9
    assert yes["opportunity"] is True
    assert yes["legs"][0]["depth"] == 10_050
    assert abs(yes["legs"][1]["cost"] - 22.0) < 1e-9


def test_unprofitable_top_of_book_is_reported_at_the_first_chunk():
    event = {
        "id": "e5",
        "negRisk": True,
        "markets": [_market("a", "ya", "na"), _market("b", "yb", "nb")],
    }
    books = {"ya": _levels((0.60, 5), (0.70, 1000)), "yb": _levels((0.50, 8), (0.70, 1000))}
    yes = next(row for row in evaluate_event(event, books) if row["kind"] == "yes_basket")
    assert yes["shares"] == 5
    assert abs(yes["profit"] - (-0.5)) < 1e-9
    assert yes["opportunity"] is False


def test_no_basket_uses_the_legs_that_have_offers():
    legs = [_market("a", "ya", "na"), _market("b", "yb", "nb"), _market("c", "yc", "nc")]
    event = {"id": "e6", "negRisk": True, "negRiskAugmented": True, "markets": legs}
    books = {"na": _book(0.40, 50), "nb": _book(0.40, 50)}
    no = next(row for row in evaluate_event(event, books) if row["kind"] == "no_basket")
    assert len(no["legs"]) == 2
    assert abs(no["profit"] - 10.0) < 1e-9


def test_planned_books_cover_only_the_side_that_can_pay():
    augmented = {
        "id": "aug",
        "negRisk": True,
        "negRiskAugmented": True,
        "markets": [
            {**_market("a", "ya", "na"), "bestAsk": 0.2, "bestBid": 0.1},
            {**_market("b", "yb", "nb"), "bestAsk": 0.2, "bestBid": 0.1},
            {**_market("c", "yc", "nc"), "active": False},
        ],
    }
    yes_event = {
        "id": "yes",
        "negRisk": True,
        "markets": [
            {**_market("d", "yd", "nd"), "bestAsk": 0.45, "bestBid": 0.40},
            {**_market("e", "ye", "ne"), "bestAsk": 0.45, "bestBid": 0.40},
        ],
    }
    no_event = {
        "id": "no",
        "negRisk": True,
        "negRiskAugmented": True,
        "markets": [
            {**_market("f", "yf", "nf"), "bestAsk": 0.60, "bestBid": 0.55},
            {**_market("g", "yg", "ng"), "bestAsk": 0.55, "bestBid": 0.50},
            {**_market("h", "yh", "nh"), "bestAsk": 0.01, "bestBid": None},
        ],
    }
    plan = plan_books([augmented, yes_event, no_event])
    assert [(p["event"]["id"], p["kind"]) for p in plan] == [
        ("yes", "yes_basket"),
        ("no", "no_basket"),
    ]
    assert plan[0]["tokens"] == ["yd", "ye"]
    assert plan[1]["tokens"] == ["nf", "ng"]


def test_books_are_fetched_in_batches_and_keep_only_asks():
    calls = []

    class Client:
        def post(self, url, json):
            calls.append((url, len(json)))
            return _Resp(
                200,
                [{"asset_id": item["token_id"], **_book(0.3, 10), "hash": "x"} for item in json],
            )

    tokens = [f"t{i}" for i in range(BOOK_BATCH + 3)]
    books = fetch_books(Settings(), Client(), tokens)
    assert [n for _, n in calls] == [BOOK_BATCH, 3]
    assert calls[0][0].endswith("/books")
    assert set(books) == set(tokens)
    assert set(books["t0"]) == {"asks"}


def test_fees_stop_the_basket_before_a_break_even_level():
    from fathom.core.fees import polymarket_fee

    a, b = _market("a", "ya", "na"), _market("b", "yb", "nb")
    for market in (a, b):
        market["feeSchedule"] = {"rate": 0.07, "exponent": 1}
    event = {"id": "e7", "negRisk": True, "markets": [a, b]}
    books = {"ya": _levels((0.40, 40), (0.495, 1000)), "yb": _levels((0.50, 1040))}
    yes = next(row for row in evaluate_event(event, books) if row["kind"] == "yes_basket")
    rate = yes["legs"][0]["fee_rate"]
    assert rate > 0
    assert yes["shares"] == 40
    expected = polymarket_fee(40, 0.40, rate) + polymarket_fee(40, 0.50, rate)
    assert abs(yes["fees"] - expected) < 1e-9
