from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class Market(BaseModel):
    venue: str
    market_id: str
    slug: str | None = None
    question: str
    category: str | None = None
    end_time: datetime | None = None
    raw: dict[str, Any] = Field(default_factory=dict)


class MarketSnapshot(BaseModel):
    venue: str
    market_id: str
    yes_price: float | None = None
    no_price: float | None = None
    mid_price: float | None = None
    volume_24h: float | None = None
    liquidity: float | None = None
    spread: float | None = None
    captured_at: datetime
    raw: dict[str, Any] = Field(default_factory=dict)


class OrderBook(BaseModel):
    venue: str
    market_id: str
    best_bid: float | None = None
    best_ask: float | None = None
    spread: float | None = None
    raw: dict[str, Any] = Field(default_factory=dict)


class Resolution(BaseModel):
    venue: str
    market_id: str
    outcome: Literal["yes", "no", "unknown"]
    resolved_at: datetime | None = None
    raw: dict[str, Any] = Field(default_factory=dict)


class Candidate(BaseModel):
    venue: str
    market_id: str
    question: str
    yes_price: float
    liquidity: float | None = None
    volume_24h: float | None = None
    spread: float | None = None
    hours_to_end: float | None = None
    category: str | None = None
    passed_rules: list[str] = Field(default_factory=list)
    strategy: str
    strategy_version: str
    resolution_rules: str | None = None
    yes_outcome: str | None = None
    event_title: str | None = None
    end_time: datetime | None = None


class ForecastEstimate(BaseModel):
    p: float = Field(ge=0.0, le=1.0)
    rationale: str
    counterargument: str
    confidence: float = Field(ge=0.0, le=1.0)

    @field_validator("rationale", "counterargument")
    @classmethod
    def non_empty(cls, v: str) -> str:
        text = v.strip()
        if not text:
            raise ValueError("must be non-empty")
        return text


class RiskDecision(BaseModel):
    allow: bool
    size_usd: float = 0.0
    reason: str
