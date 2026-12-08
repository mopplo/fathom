from datetime import UTC, datetime, timedelta

from fathom.core.models import Market, MarketSnapshot, OrderBook
from fathom.scan.filters import (
    FilterConfig,
    classify_polymarket_candidate,
    filter_polymarket_candidate,
)


def _cfg(**overrides) -> FilterConfig:
    base = FilterConfig(
        min_liquidity=2000,
        min_volume_24h=1000,
        max_spread=0.08,
        min_price=0.15,
        max_price=0.85,
        min_hours_to_end=6,
        max_hours_to_end=720,
        blacklist_categories={"macro"},
        strategy="polymarket_prob",
        strategy_version="v0.1.0",
    )
    return FilterConfig(**{**base.__dict__, **overrides})


def test_passes_good_market():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    market = Market(
        venue="polymarket",
        market_id="1",
        question="Q",
        category="crypto",
        end_time=now + timedelta(days=7),
    )
    snap = MarketSnapshot(
        venue="polymarket",
        market_id="1",
        yes_price=0.4,
        liquidity=5000,
        volume_24h=2000,
        spread=0.02,
        captured_at=now,
    )
    book = OrderBook(venue="polymarket", market_id="1", best_bid=0.39, best_ask=0.41, spread=0.02)
    cand = filter_polymarket_candidate(market, snap, book, _cfg(), now=now)
    assert cand is not None
    assert "price_band" in cand.passed_rules


def test_passes_when_spread_missing():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    market = Market(
        venue="polymarket",
        market_id="1",
        question="Q",
        category="crypto",
        end_time=now + timedelta(days=7),
    )
    snap = MarketSnapshot(
        venue="polymarket",
        market_id="1",
        yes_price=0.4,
        liquidity=5000,
        volume_24h=2000,
        spread=None,
        captured_at=now,
    )
    cand, reason = classify_polymarket_candidate(market, snap, None, _cfg(), now=now)
    assert reason == "ok"
    assert cand is not None
    assert "spread_skipped" in cand.passed_rules


def test_rejects_wide_spread():
    now = datetime(2026, 1, 1, tzinfo=UTC)
    market = Market(
        venue="polymarket",
        market_id="1",
        question="Q",
        category="crypto",
        end_time=now + timedelta(days=7),
    )
    snap = MarketSnapshot(
        venue="polymarket",
        market_id="1",
        yes_price=0.4,
        liquidity=5000,
        volume_24h=2000,
        spread=0.2,
        captured_at=now,
    )
    cand, reason = classify_polymarket_candidate(market, snap, None, _cfg(), now=now)
    assert cand is None
    assert reason == "reject_spread"


def test_rejects_cheap_ticket():
    market = Market(venue="polymarket", market_id="1", question="Q", category="crypto")
    snap = MarketSnapshot(
        venue="polymarket",
        market_id="1",
        yes_price=0.05,
        liquidity=5000,
        volume_24h=2000,
        spread=0.02,
        captured_at=datetime.now(UTC),
    )
    cand, reason = classify_polymarket_candidate(market, snap, None, _cfg())
    assert cand is None
    assert reason == "reject_price_band"


def test_rejects_blacklisted_category():
    market = Market(venue="polymarket", market_id="1", question="Q", category="macro")
    snap = MarketSnapshot(
        venue="polymarket",
        market_id="1",
        yes_price=0.4,
        liquidity=5000,
        volume_24h=2000,
        spread=0.02,
        captured_at=datetime.now(UTC),
    )
    assert filter_polymarket_candidate(market, snap, None, _cfg()) is None
