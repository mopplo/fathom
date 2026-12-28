from __future__ import annotations

from fathom.exec.types import (
    ExecControls,
    GateAllow,
    GateDecision,
    GateReject,
    OrderIntent,
    PositionView,
)

MAX_QUOTE_AGE_S = 30.0


def event_exposure_usd(positions: list[PositionView], intent: OrderIntent) -> float:
    """Notional already open on this intent's event (event_key plus event_members)."""
    event_key = intent.meta.get("event_key")
    if not event_key:
        return 0.0
    members = {str(event_key), intent.symbol_or_market}
    for raw in intent.meta.get("event_members") or []:
        members.add(str(raw))
    total = 0.0
    for pos in positions:
        if pos.qty > 0 and pos.mode == intent.mode and pos.symbol_or_market in members:
            total += pos.qty * pos.avg_price
    return total


def check(
    intent: OrderIntent,
    *,
    controls: ExecControls,
    positions: list[PositionView],
    today_pnl: float,
    last_order_age_s: float | None = None,
    max_event_usd: float | None = None,
) -> GateDecision:
    if controls.mode == "off":
        return GateReject(reason="mode_off")
    if intent.mode not in ("paper", "live"):
        return GateReject(reason="invalid_mode")
    if controls.mode != intent.mode:
        return GateReject(reason="mode_mismatch")
    # Reduce-only: halt and daily loss block new risk (buys), not exits (sells).
    # Paper ignores loss halts so a trial can keep trading; kill and pause still block.
    loss_halt = controls.halt_reason in {"daily_loss_limit", "drawdown"}
    if controls.halted and intent.side == "buy" and not (intent.mode == "paper" and loss_halt):
        return GateReject(reason=f"halted:{controls.halt_reason or 'manual'}")

    if controls.symbol_whitelist and intent.symbol_or_market.upper() not in {
        s.upper() for s in controls.symbol_whitelist
    }:
        if controls.lane == "CRYPTO":
            return GateReject(reason="symbol_not_whitelisted")

    if intent.quote_age_s > MAX_QUOTE_AGE_S:
        return GateReject(reason="stale_quote")

    if (
        intent.mode != "paper"
        and intent.side == "buy"
        and today_pnl <= -abs(controls.daily_loss_limit_usd)
    ):
        return GateReject(reason="daily_loss_limit")

    if intent.side == "buy" and intent.notional_usd > controls.max_order_usd + 1e-9:
        return GateReject(reason="max_order_usd")

    if intent.side == "sell":
        # Exits may exceed the entry-size limit after the position appreciates.
        held = sum(
            p.qty
            for p in positions
            if p.qty > 0
            and p.mode == intent.mode
            and p.symbol_or_market == intent.symbol_or_market
            and p.strategy == intent.strategy
        )
        if intent.qty > held + max(1e-12, abs(held) * 1e-9):
            return GateReject(reason="insufficient_position")

    if intent.qty <= 0 or intent.limit_price <= 0 or intent.notional_usd <= 0:
        return GateReject(reason="invalid_size")

    open_positions = [p for p in positions if p.qty > 0 and p.mode == intent.mode]
    already = any(p.symbol_or_market == intent.symbol_or_market for p in open_positions)
    if intent.side == "buy" and not already and len(open_positions) >= controls.max_open_positions:
        return GateReject(reason="max_open_positions")

    if (
        last_order_age_s is not None
        and last_order_age_s < controls.cooldown_seconds
        and intent.side == "buy"
    ):
        return GateReject(reason="cooldown")

    if max_event_usd is not None and intent.side == "buy" and intent.meta.get("event_key"):
        exposure = event_exposure_usd(positions, intent)
        if exposure + intent.notional_usd > max_event_usd + 1e-9:
            return GateReject(reason="event_exposure")

    return GateAllow()
