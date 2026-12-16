from __future__ import annotations

from datetime import datetime

from fathom.strategy.registry import StrategySpec, load_specs


def due_strategies(
    names: list[str],
    last_run: dict[str, datetime],
    now: datetime,
    specs: dict[str, StrategySpec] | None = None,
) -> list[str]:
    """Names whose cadence has elapsed since last_run. Unknown names stay due."""
    catalog = specs if specs is not None else load_specs()
    due: list[str] = []
    for name in names:
        spec = catalog.get(name)
        if spec is None:
            due.append(name)
            continue
        previous = last_run.get(spec.control) or last_run.get(name)
        if previous is None:
            due.append(name)
            continue
        elapsed = (now - previous).total_seconds()
        if elapsed >= spec.cadence_seconds:
            due.append(name)
    return due
