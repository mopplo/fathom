from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from fathom.core.config import Settings
from fathom.core.models import Candidate, Market, MarketSnapshot, OrderBook


@dataclass(frozen=True)
class FilterConfig:
    min_liquidity: float
    min_volume_24h: float
    max_spread: float
    min_price: float
    max_price: float
    min_hours_to_end: float
    max_hours_to_end: float
    blacklist_categories: set[str]
    strategy: str
    strategy_version: str

    @classmethod
    def from_settings(cls, settings: Settings) -> FilterConfig:
        return cls(
            min_liquidity=settings.min_liquidity,
            min_volume_24h=settings.min_volume_24h,
            max_spread=settings.max_spread,
            min_price=settings.min_price,
            max_price=settings.max_price,
            min_hours_to_end=settings.min_hours_to_end,
            max_hours_to_end=settings.max_hours_to_end,
            blacklist_categories=settings.blacklist_categories,
            strategy=settings.strategy_polymarket,
            strategy_version=settings.strategy_version,
        )


def classify_polymarket_candidate(
    market: Market,
    snapshot: MarketSnapshot,
    book: OrderBook | None,
    cfg: FilterConfig,
    *,
    now: datetime | None = None,
) -> tuple[Candidate | None, str]:
    """Return (candidate, reason). reason is 'ok' or a reject_* / skip tag."""
    passed: list[str] = []
    yes = snapshot.yes_price
    if yes is None:
        return None, "reject_price_missing"
    if not (cfg.min_price <= yes <= cfg.max_price):
        return None, "reject_price_band"
    passed.append("price_band")

    liquidity = snapshot.liquidity or 0.0
    if liquidity < cfg.min_liquidity:
        return None, "reject_liquidity"
    passed.append("liquidity")

    volume = snapshot.volume_24h or 0.0
    if volume < cfg.min_volume_24h:
        return None, "reject_volume"
    passed.append("volume_24h")

    spread = snapshot.spread if snapshot.spread is not None else (book.spread if book else None)
    if spread is None:
        passed.append("spread_skipped")
    elif spread > cfg.max_spread:
        return None, "reject_spread"
    else:
        passed.append("spread")

    category = (market.category or "").lower()
    if category and category in cfg.blacklist_categories:
        return None, "reject_category"
    passed.append("category")

    hours_to_end: float | None = None
    if market.end_time is not None:
        current = now or datetime.now(UTC)
        end = market.end_time if market.end_time.tzinfo else market.end_time.replace(tzinfo=UTC)
        hours_to_end = (end - current).total_seconds() / 3600.0
        if hours_to_end < cfg.min_hours_to_end or hours_to_end > cfg.max_hours_to_end:
            return None, "reject_hours"
        passed.append("hours_to_end")
    else:
        passed.append("hours_to_end_skipped")

    candidate = Candidate(
        venue=market.venue,
        market_id=market.market_id,
        question=market.question,
        yes_price=yes,
        liquidity=liquidity,
        volume_24h=volume,
        spread=spread,
        hours_to_end=hours_to_end,
        category=market.category,
        passed_rules=passed,
        strategy=cfg.strategy,
        strategy_version=cfg.strategy_version,
    )
    return candidate, "ok"


def filter_polymarket_candidate(
    market: Market,
    snapshot: MarketSnapshot,
    book: OrderBook | None,
    cfg: FilterConfig,
    *,
    now: datetime | None = None,
) -> Candidate | None:
    """Return a Candidate if all rules pass; otherwise None."""
    candidate, _reason = classify_polymarket_candidate(market, snapshot, book, cfg, now=now)
    return candidate
