from __future__ import annotations

from datetime import UTC, date, datetime

import psycopg

from fathom.db import repos


class BudgetBreaker:
    def __init__(self, conn: psycopg.Connection, daily_budget_usd: float) -> None:
        self.conn = conn
        self.daily_budget_usd = daily_budget_usd

    def spent_today(self, day: date | None = None) -> float:
        return repos.get_llm_spend_today(self.conn, day)

    def remaining(self, day: date | None = None) -> float:
        return max(0.0, self.daily_budget_usd - self.spent_today(day))

    def allow(self, estimated_cost: float = 0.0, day: date | None = None) -> bool:
        return self.spent_today(day) + estimated_cost <= self.daily_budget_usd

    def record(self, cost_usd: float, calls: int = 1, day: date | None = None) -> None:
        d = day or datetime.now(UTC).date()
        repos.add_llm_usage(self.conn, d, cost_usd, calls)
