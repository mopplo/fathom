from __future__ import annotations

import math

import pytest

from fathom.core.models import Candidate
from fathom.research.price_markets import (
    PriceContext,
    PriceQuestion,
    norm_cdf,
    parse_price_question,
    price_question,
    realized_vol,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Will the price of Bitcoin be above $42,000 on December 24?",
            PriceQuestion("BTCUSDT", "above", 42000.0),
        ),
        (
            "Will the price of Ethereum be above $2,500 on January 3?",
            PriceQuestion("ETHUSDT", "above", 2500.0),
        ),
        (
            "Will Bitcoin reach $90,000 by December 31, 2026?",
            PriceQuestion("BTCUSDT", "touch_up", 90000.0),
        ),
        (
            "Will Bitcoin reach $50,000 December 21-27?",
            PriceQuestion("BTCUSDT", "touch_up", 50000.0),
        ),
        (
            "Will Bitcoin dip to $32,500 in December?",
            PriceQuestion("BTCUSDT", "touch_down", 32500.0),
        ),
        (
            "Will ETH dip to $1,800 by March 31?",
            PriceQuestion("ETHUSDT", "touch_down", 1800.0),
        ),
    ],
)
def test_parse_price_question(text, expected):
    assert parse_price_question(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Bitcoin Up or Down - December 24, 6:35AM-6:40AM ET",
        "Will Satoshi move any Bitcoin in 2026?",
        "Will Solana reach $300 by December 31?",
        "Will Coinbase be above $300 on December 24?",
        "Will the price of Bitcoin be above $1.2 trillion market cap?",
        "",
    ],
)
def test_unparseable_questions_fall_back_to_the_llm(text):
    assert parse_price_question(text) is None


def test_norm_cdf_known_values():
    assert norm_cdf(0.0) == pytest.approx(0.5)
    assert norm_cdf(1.0) == pytest.approx(0.8413447, abs=1e-6)
    assert norm_cdf(-1.96) == pytest.approx(0.0249979, abs=1e-6)


def test_realized_vol_matches_hand_calc():
    # Alternating +1% / -1% log returns: stdev is just above 1%, annualized by sqrt(8760).
    closes = [100.0]
    for i in range(200):
        closes.append(closes[-1] * math.exp(0.01 if i % 2 == 0 else -0.01))
    vol = realized_vol(closes)
    assert vol == pytest.approx(0.01 * math.sqrt(8760), rel=0.01)
    assert realized_vol([100.0, 101.0]) is None


def _ctx(spot=100.0, sigma=0.5) -> PriceContext:
    return PriceContext(spot={"BTCUSDT": spot}, sigma={"BTCUSDT": sigma})


def test_above_at_the_money_is_half_and_monotone_in_strike():
    atm = price_question(PriceQuestion("BTCUSDT", "above", 100.0), _ctx(), hours=24)
    assert atm == pytest.approx(0.5, abs=1e-9)
    lo = price_question(PriceQuestion("BTCUSDT", "above", 90.0), _ctx(), hours=24)
    hi = price_question(PriceQuestion("BTCUSDT", "above", 110.0), _ctx(), hours=24)
    assert hi < atm < lo


def test_above_matches_closed_form():
    sigma, hours = 0.5, 24.0
    t = hours / 8760
    expected = norm_cdf(math.log(100.0 / 95.0) / (sigma * math.sqrt(t)))
    got = price_question(PriceQuestion("BTCUSDT", "above", 95.0), _ctx(sigma=sigma), hours=hours)
    assert got == pytest.approx(expected)


def test_touch_uses_reflection_and_is_twice_the_terminal_tail():
    sigma, hours = 0.5, 72.0
    t = hours / 8760
    z = abs(math.log(110.0 / 100.0)) / (sigma * math.sqrt(t))
    expected = 2 * norm_cdf(-z)
    up = price_question(PriceQuestion("BTCUSDT", "touch_up", 110.0), _ctx(sigma=sigma), hours)
    assert up == pytest.approx(expected)
    mirror = PriceQuestion("BTCUSDT", "touch_down", 100.0 / 1.1)
    down = price_question(mirror, _ctx(sigma=sigma), hours)
    assert down == pytest.approx(expected, rel=1e-3)


def test_already_through_the_barrier_is_near_certain():
    p = price_question(PriceQuestion("BTCUSDT", "touch_up", 90.0), _ctx(), hours=48)
    assert p == pytest.approx(0.995)
    p = price_question(PriceQuestion("BTCUSDT", "touch_down", 110.0), _ctx(), hours=48)
    assert p == pytest.approx(0.995)


def test_probabilities_are_clipped_away_from_zero_and_one():
    far = price_question(PriceQuestion("BTCUSDT", "above", 1000.0), _ctx(), hours=1)
    assert far == pytest.approx(0.005)
    near = price_question(PriceQuestion("BTCUSDT", "above", 1.0), _ctx(), hours=1)
    assert near == pytest.approx(0.995)


def test_missing_inputs_return_none():
    q = PriceQuestion("BTCUSDT", "above", 100.0)
    assert price_question(q, PriceContext(spot={}, sigma={}), hours=24) is None
    assert price_question(q, _ctx(), hours=0) is None
    assert price_question(q, _ctx(), hours=None) is None
    assert price_question(q, _ctx(sigma=0.0), hours=24) is None


def test_context_prices_a_candidate_end_to_end():
    cand = Candidate(
        venue="polymarket",
        market_id="m1",
        question="Will Bitcoin dip to $90 by December 31, 2026?",
        yes_price=0.3,
        hours_to_end=100.0,
        strategy="polymarket_prob",
        strategy_version="v0.1.0",
    )
    result = _ctx().price_candidate(cand)
    assert result is not None
    assert result.model == "quant_lognormal"
    assert result.prompt_version == "qv1"
    assert result.cost_usd == 0.0 and result.tokens_in == 0
    assert result.estimate is not None
    assert 0.005 <= result.estimate.p <= 0.995
    assert "sigma" in result.estimate.rationale

    cand.question = "Will Satoshi move any Bitcoin in 2026?"
    assert _ctx().price_candidate(cand) is None


def _bars(n: int, start: float = 100.0) -> list[dict]:
    out = []
    px = start
    for i in range(n):
        px *= math.exp(0.004 if i % 2 == 0 else -0.004)
        out.append({"close": px})
    return out


def test_build_context_uses_live_spot_and_falls_back_to_last_close():
    from datetime import UTC, datetime

    from fathom.research.price_markets import build_price_context

    now = datetime(2026, 12, 24, tzinfo=UTC)
    bars = {"BTCUSDT": _bars(400), "ETHUSDT": _bars(50)}

    ctx = build_price_context(
        now=now,
        symbols=["BTCUSDT", "ETHUSDT"],
        load_klines=lambda sym, _s, _e: bars[sym],
        fetch_spot=lambda syms: {"BTCUSDT": 123.0},
    )
    assert ctx.spot == {"BTCUSDT": 123.0}
    assert set(ctx.sigma) == {"BTCUSDT"}  # ETH has too few bars to trust a vol estimate

    def broken(_syms):
        raise RuntimeError("down")

    ctx = build_price_context(
        now=now,
        symbols=["BTCUSDT"],
        load_klines=lambda sym, _s, _e: bars[sym],
        fetch_spot=broken,
    )
    assert ctx.spot["BTCUSDT"] == pytest.approx(bars["BTCUSDT"][-1]["close"])


def test_build_context_survives_kline_failures():
    from datetime import UTC, datetime

    from fathom.research.price_markets import build_price_context

    def boom(*_a):
        raise RuntimeError("db")

    ctx = build_price_context(
        now=datetime(2026, 12, 24, tzinfo=UTC),
        symbols=["BTCUSDT"],
        load_klines=boom,
        fetch_spot=lambda _s: {},
    )
    assert ctx.spot == {} and ctx.sigma == {}
