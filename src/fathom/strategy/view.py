from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

ViewKind = Literal["probability", "target_weight", "alert"]


@dataclass(frozen=True)
class View:
    """What a strategy believes. Sizing and order placement happen elsewhere."""

    instrument: str
    kind: ViewKind
    value: float
    confidence: float = 1.0
    event_key: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)
