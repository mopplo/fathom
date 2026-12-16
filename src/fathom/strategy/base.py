from __future__ import annotations

from datetime import timedelta
from typing import Protocol

from fathom.strategy.context import StrategyContext
from fathom.strategy.view import View


class Strategy(Protocol):
    name: str
    version: str
    lane: str
    cadence: timedelta

    def on_tick(self, ctx: StrategyContext) -> list[View]: ...
