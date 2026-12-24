"""Price BTC/ETH threshold markets from a volatility model instead of asking an LLM.

"Will Bitcoin be above $X on DATE", "reach $X" and "dip to $X" are questions about a
price path, and the LLM has no information the spot price and volatility do not already
contain. Those markets get a zero-drift log-normal probability; scoring them with the same
Brier machinery shows whether the crowd or the model is closer.
"""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from fathom.core.models import Candidate, ForecastEstimate
from fathom.research.client import ResearchResult

logger = logging.getLogger("fathom.price_markets")

MODEL_NAME = "quant_lognormal"
PROMPT_VERSION_QUANT = "qv1"
HOURS_PER_YEAR = 8760.0
P_MIN, P_MAX = 0.005, 0.995
VOL_LOOKBACK_DAYS = 30
MIN_VOL_BARS = 24 * 7

_ASSETS = {
    "bitcoin": "BTCUSDT",
    "btc": "BTCUSDT",
    "ethereum": "ETHUSDT",
    "ether": "ETHUSDT",
    "eth": "ETHUSDT",
}
_ASSET = r"(bitcoin|btc|ethereum|ether|eth)"
# Atomic number so "$1.2 trillion" cannot backtrack into a bogus "$1".
_USD = r"\$\s?((?>\d[\d,]*(?:\.\d+)?))(?!\s*(?:k|m|b|t|trillion|billion|million)\b)"
_ABOVE = re.compile(rf"price of {_ASSET} be above {_USD}", re.IGNORECASE)
_REACH = re.compile(rf"\b{_ASSET} reach {_USD}", re.IGNORECASE)
_DIP = re.compile(rf"\b{_ASSET} dip to {_USD}", re.IGNORECASE)


@dataclass(frozen=True)
class PriceQuestion:
    symbol: str
    kind: str  # "above" | "touch_up" | "touch_down"
    strike: float


def parse_price_question(text: str) -> PriceQuestion | None:
    for pattern, kind in ((_ABOVE, "above"), (_REACH, "touch_up"), (_DIP, "touch_down")):
        match = pattern.search(text or "")
        if not match:
            continue
        symbol = _ASSETS[match.group(1).lower()]
        try:
            strike = float(match.group(2).replace(",", ""))
        except ValueError:
            return None
        if strike <= 0:
            return None
        return PriceQuestion(symbol, kind, strike)
    return None


def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def realized_vol(closes: Sequence[float]) -> float | None:
    """Annualized stdev of hourly log returns."""
    rets = [
        math.log(b / a) for a, b in zip(closes, closes[1:], strict=False) if a > 0 and b > 0
    ]
    if len(rets) < 2:
        return None
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
    return math.sqrt(var) * math.sqrt(HOURS_PER_YEAR)


def price_question(
    question: PriceQuestion, ctx: PriceContext, hours: float | None
) -> float | None:
    spot = ctx.spot.get(question.symbol)
    sigma = ctx.sigma.get(question.symbol)
    if not spot or spot <= 0 or not sigma or sigma <= 0 or not hours or hours <= 0:
        return None
    scale = sigma * math.sqrt(hours / HOURS_PER_YEAR)
    log_gap = math.log(spot / question.strike)
    if question.kind == "above":
        p = norm_cdf(log_gap / scale)
    elif question.kind == "touch_up":
        p = 1.0 if spot >= question.strike else 2.0 * norm_cdf(-abs(log_gap) / scale)
    else:
        p = 1.0 if spot <= question.strike else 2.0 * norm_cdf(-abs(log_gap) / scale)
    return min(P_MAX, max(P_MIN, p))


@dataclass
class PriceContext:
    spot: dict[str, float] = field(default_factory=dict)
    sigma: dict[str, float] = field(default_factory=dict)

    def price_candidate(self, candidate: Candidate) -> ResearchResult | None:
        question = parse_price_question(candidate.question)
        if question is None:
            return None
        p = price_question(question, self, candidate.hours_to_end)
        if p is None:
            return None
        spot = self.spot[question.symbol]
        sigma = self.sigma[question.symbol]
        return ResearchResult(
            estimate=ForecastEstimate(
                p=p,
                rationale=(
                    f"{question.kind} {question.symbol} strike {question.strike:g}: "
                    f"spot {spot:.2f}, sigma {sigma:.2f} (30d realized), "
                    f"{candidate.hours_to_end:.1f}h to expiry, zero-drift log-normal."
                ),
                counterargument=(
                    "Ignores jumps, fat tails and drift; volatility is backward looking."
                ),
                confidence=0.5,
            ),
            triaged_in=True,
            model=MODEL_NAME,
            prompt_version=PROMPT_VERSION_QUANT,
            tokens_in=0,
            tokens_out=0,
            cost_usd=0.0,
        )


SpotFetcher = Callable[[list[str]], dict[str, float]]
KlineLoader = Callable[[str, datetime, datetime], list[dict[str, Any]]]


def build_price_context(
    *,
    now: datetime,
    symbols: Sequence[str],
    load_klines: KlineLoader,
    fetch_spot: SpotFetcher,
) -> PriceContext:
    """Realized vol from stored hourly bars, spot from a live ticker (last close as fallback)."""
    ctx = PriceContext()
    start = now - timedelta(days=VOL_LOOKBACK_DAYS)
    last_close: dict[str, float] = {}
    for symbol in symbols:
        try:
            rows = load_klines(symbol, start, now)
        except Exception:
            logger.warning("kline load failed for %s", symbol, exc_info=True)
            continue
        closes = [float(r["close"]) for r in rows]
        if len(closes) < MIN_VOL_BARS:
            continue
        vol = realized_vol(closes)
        if vol is None or vol <= 0:
            continue
        ctx.sigma[symbol] = vol
        last_close[symbol] = closes[-1]
    try:
        live = fetch_spot(list(ctx.sigma))
    except Exception:
        logger.warning("spot fetch failed; using last stored close", exc_info=True)
        live = {}
    for symbol in ctx.sigma:
        price = live.get(symbol) or last_close.get(symbol)
        if price and price > 0:
            ctx.spot[symbol] = float(price)
    return ctx
