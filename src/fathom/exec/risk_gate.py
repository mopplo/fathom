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


def check(
    intent: OrderIntent,
    *,
    controls: ExecControls,
    positions: list[PositionView],
    today_pnl: float,
    last_order_age_s: float | None = None,
) -> GateDecision:
    if controls.mode == "off":
        return GateReject(reason="mode_off")
    if intent.mode not in ("paper", "live"):
        return GateReject(reason="invalid_mode")
    if controls.mode != intent.mode:
        return GateReject(reason="mode_mismatch")
    # Reduce-only: halt and daily loss block new risk (buys), not exits (sells).
    if controls.halted and intent.side == "buy":
        return GateReject(reason=f"halted:{controls.halt_reason or 'manual'}")

    if controls.symbol_whitelist and intent.symbol_or_market.upper() not in {
        s.upper() for s in controls.symbol_whitelist
    }:
        # PRED uses market ids; empty whitelist means allow-all for that strategy
        if controls.lane == "CRYPTO":
            return GateReject(reason="symbol_not_whitelisted")

    if intent.quote_age_s > MAX_QUOTE_AGE_S:
        return GateReject(reason="stale_quote")

    if intent.side == "buy" and today_pnl <= -abs(controls.daily_loss_limit_usd):
        return GateReject(reason="daily_loss_limit")

    if intent.notional_usd > controls.max_order_usd + 1e-9:
        return GateReject(reason="max_order_usd")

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

    return GateAllow()
