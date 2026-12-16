from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from fathom.strategy.marketdata import MarketDataView


class FeatureStore(Protocol):
    def get(self, key: str) -> Any: ...


class EmptyFeatures:
    def get(self, key: str) -> Any:
        return None


@dataclass(frozen=True)
class PositionSnapshot:
    instrument: str
    qty: float
    avg_price: float = 0.0


@dataclass(frozen=True)
class StrategyContext:
    now: datetime
    data: MarketDataView
    positions: dict[str, PositionSnapshot]
    features: FeatureStore
