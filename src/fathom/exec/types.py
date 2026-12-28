from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Mode = Literal["off", "paper", "live"]
Lane = Literal["PRED", "CRYPTO", "CHAIN"]
Side = Literal["buy", "sell"]
Target = Literal["long", "flat", "yes"]


@dataclass(frozen=True)
class Signal:
    strategy: str
    lane: Lane
    venue: str
    symbol_or_market: str
    target: Target
    side: Side
    price: float
    qty: float | None
    notional_usd: float | None
    signal_key: str
    quote_age_s: float = 0.0
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class OrderIntent:
    strategy: str
    lane: Lane
    venue: str
    symbol_or_market: str
    side: Side
    qty: float
    limit_price: float
    notional_usd: float
    mode: Mode
    client_order_id: str
    signal_key: str
    quote_age_s: float = 0.0
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class OrderResult:
    status: Literal["filled", "partial", "rejected", "submitted", "cancelled", "unknown"]
    price: float = 0.0
    qty: float = 0.0
    fee_usd: float = 0.0
    slippage_usd: float = 0.0
    venue_order_id: str | None = None
    venue_fill_id: str | None = None
    reject_reason: str = ""
    fill_model: str = ""
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GateAllow:
    ok: Literal[True] = True


@dataclass(frozen=True)
class GateReject:
    ok: Literal[False] = False
    reason: str = ""


GateDecision = GateAllow | GateReject


@dataclass(frozen=True)
class ExecControls:
    strategy: str
    lane: Lane
    mode: Mode
    halted: bool
    halt_reason: str
    daily_loss_limit_usd: float
    max_order_usd: float
    max_open_positions: int
    bankroll_usd: float
    symbol_whitelist: tuple[str, ...]
    cooldown_seconds: int
    paper_max_order_usd: float | None = None


@dataclass(frozen=True)
class PositionView:
    strategy: str
    symbol_or_market: str
    mode: Mode
    side: str
    qty: float
    avg_price: float
    realized_pnl_usd: float
