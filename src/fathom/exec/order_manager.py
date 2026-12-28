from __future__ import annotations

import uuid
from dataclasses import replace
from typing import Any

from fathom.exec.idempotency import client_order_id
from fathom.exec.types import Mode, OrderIntent, PositionView
from fathom.portfolio.sizer import TargetPosition

RETRYABLE_REJECTIONS = {
    "quote_unavailable",
    "stale_quote",
    "fee_unavailable",
    "book_insufficient",
    "ioc_unfilled",
    "cooldown",
}


def order_from_target(
    target: TargetPosition,
    position_qty: float,
    *,
    strategy: str,
    lane: str,
    venue: str,
    symbol: str,
    mode: Mode,
    signal_key: str,
    quote_age_s: float = 0.0,
    meta: dict[str, Any] | None = None,
) -> OrderIntent | None:
    """Buy or sell only the gap between the target quantity and the open quantity."""
    delta = target.qty - position_qty
    if abs(delta) <= 1e-12 or target.limit_price <= 0:
        return None
    side = "buy" if delta > 0 else "sell"
    qty = abs(delta)
    payload = dict(meta or {})
    if target.event_key:
        payload["event_key"] = target.event_key
    return OrderIntent(
        strategy=strategy,
        lane=lane,  # type: ignore[arg-type]
        venue=venue,
        symbol_or_market=symbol,
        side=side,
        qty=qty,
        limit_price=target.limit_price,
        notional_usd=qty * target.limit_price,
        mode=mode,
        client_order_id=client_order_id(strategy, signal_key),
        signal_key=signal_key,
        quote_age_s=quote_age_s,
        meta=payload,
    )


def submit_intent(
    engine: Any,
    intent: OrderIntent,
    signal: Any,
    mode: Mode,
    controls: Any,
    repos: Any,
) -> dict[str, Any]:
    """Order state machine: pending commit, venue call, then fill or reject commit."""
    from fathom.exec.adapters.binance_live import BinanceLiveAdapter
    from fathom.exec.risk_gate import check as risk_check
    from fathom.exec.types import ExecControls

    if mode == "live" and hasattr(repos, "unresolved_live_orders"):
        unresolved = repos.unresolved_live_orders(engine.conn, intent.strategy)
        if unresolved:
            return {
                "status": "unknown",
                "reason": "unresolved_live_order",
                "order_id": unresolved[0]["id"],
            }

    existing = repos.find_exec_order_by_client_id(engine.conn, intent.client_order_id)
    if (
        existing
        and existing.get("status") == "rejected"
        and hasattr(repos, "latest_exec_order_for_signal")
    ):
        latest = repos.latest_exec_order_for_signal(
            engine.conn, intent.strategy, signal.signal_key, mode
        )
        if latest:
            existing = latest
    if (
        existing
        and existing.get("status") == "rejected"
        and (intent.side == "sell" or existing.get("reject_reason") in RETRYABLE_REJECTIONS)
    ):
        # A rejected exit must remain retryable on the same bar.
        retry_key = f"{intent.signal_key}|retry|{uuid.uuid4().hex}"
        intent = replace(intent, client_order_id=client_order_id(intent.strategy, retry_key))
        existing = None
    if existing:
        return {
            "status": "duplicate",
            "order_id": existing["id"],
            "client_order_id": intent.client_order_id,
        }

    positions = engine._positions(signal.strategy, mode)
    today_pnl: float | None = None
    if hasattr(repos, "today_equity_change"):
        today_pnl = repos.today_equity_change(engine.conn, signal.strategy, mode)
    if today_pnl is None:
        today_pnl = repos.today_exec_pnl(engine.conn, signal.strategy, mode)
    last_age = repos.last_order_age_seconds(
        engine.conn, signal.strategy, signal.symbol_or_market, mode
    )
    max_event = None
    if intent.meta.get("event_key"):
        max_event = controls.bankroll_usd * engine.settings.max_unresolved_exposure_pct
    gate_controls = controls
    if controls.mode != mode:
        gate_controls = ExecControls(
            strategy=controls.strategy,
            lane=controls.lane,
            mode=mode,
            halted=controls.halted,
            halt_reason=controls.halt_reason,
            daily_loss_limit_usd=controls.daily_loss_limit_usd,
            max_order_usd=controls.max_order_usd,
            max_open_positions=controls.max_open_positions,
            bankroll_usd=controls.bankroll_usd,
            symbol_whitelist=controls.symbol_whitelist,
            cooldown_seconds=controls.cooldown_seconds,
        )
    decision = risk_check(
        intent,
        max_event_usd=max_event,
        controls=gate_controls,
        positions=positions,
        today_pnl=today_pnl,
        last_order_age_s=last_age,
    )
    if decision.ok and intent.lane == "PRED" and intent.side == "buy":
        from fathom.exec.types import GateReject

        if hasattr(repos, "get_open_exposure_usd"):
            exposure = float(repos.get_open_exposure_usd(engine.conn))
            limit = min(
                engine.settings.max_total_exposure_pct,
                engine.settings.max_unresolved_exposure_pct,
            ) * engine.settings.bankroll_usd
            if exposure + intent.notional_usd > limit + 1e-9:
                decision = GateReject(reason="exposure_cap")
        forecast_id = intent.meta.get("forecast_id")
        if decision.ok and forecast_id is not None and hasattr(repos, "forecast_age_hours"):
            age_h = repos.forecast_age_hours(engine.conn, int(forecast_id))
            if age_h is None or age_h > 24.0:
                decision = GateReject(reason="stale_forecast")
    signal_json = {"signal_key": signal.signal_key, **signal.meta}
    signal_json.pop("book", None)
    for key in ("signal_price", "quote", "execution_model", "polymarket_fee_rate"):
        if key in intent.meta:
            signal_json[key] = intent.meta[key]
    if not decision.ok:
        if hasattr(repos, "latest_exec_order_for_symbol"):
            previous = repos.latest_exec_order_for_symbol(
                engine.conn, intent.strategy, intent.symbol_or_market, mode
            )
            if (
                previous
                and previous.get("status") == "rejected"
                and previous.get("side") == intent.side
                and previous.get("reject_reason") == decision.reason
            ):
                if decision.reason == "daily_loss_limit":
                    repos.halt_exec_strategy(
                        engine.conn, signal.strategy, reason="daily_loss_limit"
                    )
                    engine.conn.commit()
                return {
                    "status": "rejected",
                    "reason": decision.reason,
                    "order_id": previous["id"],
                    "duplicate_rejection": True,
                }
        order_id = repos.insert_exec_order(
            engine.conn,
            client_order_id=intent.client_order_id,
            strategy=intent.strategy,
            lane=intent.lane,
            venue=intent.venue,
            symbol_or_market=intent.symbol_or_market,
            side=intent.side,
            qty=intent.qty,
            limit_price=intent.limit_price,
            notional_usd=intent.notional_usd,
            mode=mode,
            status="rejected",
            reject_reason=decision.reason,
            signal_json=signal_json,
            strategy_version=str(signal.meta.get("strategy_version") or ""),
        )
        if decision.reason == "daily_loss_limit":
            repos.halt_exec_strategy(engine.conn, signal.strategy, reason="daily_loss_limit")
        engine.conn.commit()
        return {"status": "rejected", "reason": decision.reason, "order_id": order_id}

    order_id = repos.insert_exec_order(
        engine.conn,
        client_order_id=intent.client_order_id,
        strategy=intent.strategy,
        lane=intent.lane,
        venue=intent.venue,
        symbol_or_market=intent.symbol_or_market,
        side=intent.side,
        qty=intent.qty,
        limit_price=intent.limit_price,
        notional_usd=intent.notional_usd,
        mode=mode,
        status="pending",
        signal_json=signal_json,
        strategy_version=str(signal.meta.get("strategy_version") or ""),
    )
    engine.conn.commit()

    if mode == "live":
        try:
            if engine.live is None:
                engine.live = BinanceLiveAdapter(engine.settings)
            result = engine.live.place(intent)
        except Exception as exc:  # noqa: BLE001 — the exchange may have accepted the order
            from fathom.exec.types import OrderResult

            result = OrderResult(status="unknown", reject_reason=f"binance_unknown:{exc}")
    else:
        result = engine.paper.place(intent)

    if mode == "live" and result.status not in ("filled", "partial", "rejected"):
        reason = result.reject_reason or f"order_{result.status}"
        repos.update_exec_order_status(
            engine.conn,
            order_id,
            status="unknown",
            reject_reason=reason,
            venue_order_id=result.venue_order_id,
        )
        engine.conn.commit()
        from fathom.exec.safety import alert

        alert(
            engine.settings,
            f"Fathom: live order {order_id} for {intent.strategy} is unknown. "
            "Further orders are blocked until the exchange confirms it.",
        )
        return {"status": "unknown", "reason": reason, "order_id": order_id, "mode": mode}

    if result.status == "rejected":
        repos.update_exec_order_status(
            engine.conn,
            order_id,
            status="rejected",
            reject_reason=result.reject_reason,
            fill_model=result.fill_model or None,
            quote_snapshot=(result.raw or {}).get("quote_snapshot"),
        )
        engine.conn.commit()
        return {"status": "rejected", "reason": result.reject_reason, "order_id": order_id}

    db_status = result.status if result.status in ("filled", "partial") else "submitted"
    extra: dict[str, Any] = {}
    if (result.raw or {}).get("venue_detail") is not None:
        extra["venue_detail"] = result.raw["venue_detail"]
    repos.update_exec_order_status(
        engine.conn,
        order_id,
        status=db_status,
        venue_order_id=result.venue_order_id,
        filled_qty=result.qty,
        fill_model=result.fill_model or None,
        quote_snapshot=(result.raw or {}).get("quote_snapshot"),
        **extra,
    )
    if result.status in ("filled", "partial") and result.qty > 0:
        fill_realized = engine._apply_fill_to_position(
            strategy=signal.strategy,
            lane=signal.lane,
            symbol=signal.symbol_or_market,
            mode=mode,
            side=signal.side,
            qty=result.qty,
            price=result.price,
            fee_usd=result.fee_usd,
            meta=intent.meta,
        )
        repos.insert_exec_fill(
            engine.conn,
            order_id=order_id,
            price=result.price,
            qty=result.qty,
            fee_usd=result.fee_usd,
            slippage_usd=result.slippage_usd,
            mode=mode,
            venue_fill_id=result.venue_fill_id,
            realized_pnl_usd=fill_realized,
        )
    engine.conn.commit()
    return {
        "status": result.status,
        "order_id": order_id,
        "mode": mode,
        "price": result.price,
        "qty": result.qty,
        "fill_model": result.fill_model,
    }


def position_qty(positions: list[PositionView], symbol: str) -> float:
    for pos in positions:
        if pos.symbol_or_market == symbol and pos.qty > 0:
            return pos.qty
    return 0.0
