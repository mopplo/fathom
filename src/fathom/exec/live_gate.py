from __future__ import annotations

from dataclasses import dataclass

import psycopg

from fathom.core.config import Settings
from fathom.db import repos
from fathom.strategy.registry import find_spec, promotion_ok


@dataclass(frozen=True)
class LiveGateResult:
    allow: bool
    reason: str


def check_live_gate(
    conn: psycopg.Connection,
    *,
    strategy: str,
    settings: Settings,
    db_mode: str,
    report: dict | None = None,
) -> LiveGateResult:
    if not settings.exec_live_enabled:
        return LiveGateResult(False, "exec_live_enabled_false")
    if db_mode != "live":
        return LiveGateResult(False, "db_mode_not_live")

    spec = find_spec(strategy)
    if spec is None:
        return LiveGateResult(False, "unknown_strategy")

    if report is None:
        report = repos.latest_backtest_report(conn, spec.name) or repos.latest_backtest_report(
            conn, spec.control
        )
    if not report:
        return LiveGateResult(False, "no_evaluation_report")

    ok, reason = promotion_ok(report, spec.promotion)
    if not ok:
        return LiveGateResult(False, reason)
    return LiveGateResult(True, "ok")
