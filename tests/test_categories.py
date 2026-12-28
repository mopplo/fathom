from __future__ import annotations

import pytest

from fathom.adapters.categories import classify_market


def _row(question: str, *, event_title: str = "", series: str = "", ticker: str = "", **extra):
    event = {"title": event_title, "seriesSlug": series, "ticker": ticker}
    return {"question": question, "events": [event], **extra}


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        (_row("Spurs vs. Knicks", sportsMarketType="moneyline", series="nba-2026"), "sports"),
        (_row("Spread: Bengals (-5.5)", sportsMarketType="spreads"), "sports"),
        (
            _row(
                "Will Aston Villa win the 2026-27 English Premier League?",
                event_title="EPL: 2027 Champion",
            ),
            "sports",
        ),
        (
            _row(
                "Will the price of Bitcoin be above $42,000 on December 24?",
                series="btc-multi-strikes-weekly",
            ),
            "crypto",
        ),
        (_row("Will Satoshi move any Bitcoin by June 30, 2027?"), "crypto"),
        (_row("Will Variational launch a token by December 31, 2026?"), "crypto"),
        (_row("Will ETH reach $5,000 in 2026?"), "crypto"),
        (
            _row(
                "Will the Fed increase interest rates by 50+ bps after the meeting?",
                series="fomc",
            ),
            "economics",
        ),
        (_row("US recession by end of 2026?", series="us-recession-by"), "economics"),
        (_row("Will Anthropic have the best AI model at the end of December?"), "tech"),
        (_row("Will the average Ornn H100 rental price in January 2027 be above $2?"), "tech"),
        (_row("Jensen Huang announced resignation or removal again by December 31?"), "tech"),
        (_row("Will Marine Le Pen win the 2027 French presidential election?"), "politics"),
        (_row("Will the U.S. invade Iran before 2027?"), "politics"),
        (_row("US strike on Cuba by December 31?"), "politics"),
        (_row("Will Elon Musk post 360-379 tweets from December 18 to December 25?"), "culture"),
        (_row("Will Spider-Man die in Avengers: Doomsday?"), "culture"),
        (_row("Will aliens land tomorrow?"), "other"),
    ],
)
def test_classify_market(row, expected):
    assert classify_market(row) == expected


def test_explicit_category_from_api_wins():
    assert classify_market({"question": "Q", "category": "Crypto"}) == "crypto"


def test_group_item_title_is_never_used_as_category():
    row = _row("Will aliens land tomorrow?", groupItemTitle="Spread -4.5")
    assert classify_market(row) == "other"


def test_missing_events_and_blank_values_are_safe():
    assert classify_market({}) == "other"
    assert classify_market({"question": None, "events": None}) == "other"
    assert classify_market({"question": "Will BTC hit 100k?", "events": [None]}) == "crypto"


def test_polymarket_adapter_uses_classifier_not_group_item_title():
    from fathom.adapters.polymarket import PolymarketAdapter
    from fathom.core.config import Settings

    adapter = PolymarketAdapter(Settings())
    market = adapter._to_market(
        {
            "conditionId": "0x1",
            "question": "Will Bitcoin dip to $40,000 by December 31, 2026?",
            "groupItemTitle": "↓ 40,000",
            "category": None,
        }
    )
    assert market.category == "crypto"


def test_plan_updates_only_changes_rows_that_differ():
    from fathom.jobs.recategorize import plan_updates

    rows = [
        {
            "venue": "polymarket",
            "market_id": "a",
            "category": "Spread -4.5",
            "raw": {"question": "Will Bitcoin dip to $40,000?", "groupItemTitle": "Spread -4.5"},
        },
        {
            "venue": "polymarket",
            "market_id": "b",
            "category": "crypto",
            "raw": '{"question": "Will Bitcoin dip to $40,000?"}',
        },
        {"venue": "polymarket", "market_id": "c", "category": "x", "raw": None},
    ]
    assert plan_updates(rows) == [
        ("polymarket", "a", "crypto"),
        ("polymarket", "c", "other"),
    ]
