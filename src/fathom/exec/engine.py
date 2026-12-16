from __future__ import annotations

import logging
from typing import Any, Literal

import psycopg

from fathom.core.config import Settings
from fathom.db import repos
from fathom.exec.adapters.binance_live import BinanceLiveAdapter
from fathom.exec.adapters.paper import PaperAdapter
from fathom.exec.idempotency import client_order_id
from fathom.exec.live_gate import check_live_gate
from fathom.exec.risk_gate import check as risk_check
from fathom.exec.strategies import resolve_strategy, strategy_control_name
from fathom.exec.types import (
    ExecControls,
    Mode,
    OrderIntent,
    PositionView,
    Signal,
)

logger = logging.getLogger("fathom.exec")


def _parse_controls(row: dict[str, Any]) -> ExecControls:
    wl = tuple(
        s.strip().upper()
        for s in str(row.get("symbol_whitelist") or "").split(",")
        if s.strip()
    )
    return ExecControls(
        strategy=str(row["strategy"]),
        lane=row["lane"],  # type: ignore[arg-type]
        mode=row["mode"],  # type: ignore[arg-type]
        halted=bool(row["halted"]),
        halt_reason=str(row.get("halt_reason") or ""),
        daily_loss_limit_usd=float(row["daily_loss_limit_usd"]),
        max_order_usd=float(row["max_order_usd"]),
        max_open_positions=int(row["max_open_positions"]),
        bankroll_usd=float(row["bankroll_usd"]),
        symbol_whitelist=wl,
        cooldown_seconds=int(row.get("cooldown_seconds") or 300),
    )


class ExecutionEngine:
    def __init__(
        self,
        conn: psycopg.Connection,
        settings: Settings,
        *,
        paper: PaperAdapter | None = None,
        live: BinanceLiveAdapter | None = None,
    ) -> None:
        self.conn = conn
        self.settings = settings
        self.paper = paper or PaperAdapter(settings)
        self.live = live

    def _ensure_controls(self, strategy: str, lane: str) -> ExecControls:
        row = repos.get_exec_controls(self.conn, strategy)
        if row is None:
            repos.upsert_exec_controls(
                self.conn,
                strategy=strategy,
                lane=lane,
                mode="paper",
                max_order_usd=(
                    self.settings.exec_live_max_order_usd
                    if lane == "CRYPTO"
                    else self.settings.pred_edge_max_notional_usd
                ),
                bankroll_usd=(
                    100.0 if lane == "CRYPTO" else self.settings.bankroll_usd
                ),
                daily_loss_limit_usd=5.0 if lane == "CRYPTO" else 25.0,
                symbol_whitelist=(
                    ",".join(self.settings.paper_symbol_list)
                    if lane == "CRYPTO"
                    else ""
                ),
            )
            row = repos.get_exec_controls(self.conn, strategy)
            assert row is not None
        return _parse_controls(row)

    def _positions(self, strategy: str, mode: Mode) -> list[PositionView]:
        rows = repos.list_exec_positions(self.conn, strategy=strategy, mode=mode)
        return [
            PositionView(
                strategy=r["strategy"],
                symbol_or_market=r["symbol_or_market"],
                mode=r["mode"],  # type: ignore[arg-type]
                side=r["side"],
                qty=float(r["qty"]),
                avg_price=float(r["avg_price"]),
                realized_pnl_usd=float(r["realized_pnl_usd"]),
            )
            for r in rows
        ]

    def _signal_to_intent(self, signal: Signal, mode: Mode, controls: ExecControls) -> OrderIntent:
        qty = signal.qty or 0.0
        notional = signal.notional_usd or (qty * signal.price)
        # Cap buy notional by control max_order for CRYPTO live/paper safety
        if signal.side == "buy" and notional > controls.max_order_usd:
            notional = controls.max_order_usd
            qty = notional / signal.price if signal.price else 0.0
        coid = client_order_id(signal.strategy, signal.signal_key)
        return OrderIntent(
            strategy=signal.strategy,
            lane=signal.lane,
            venue=signal.venue,
            symbol_or_market=signal.symbol_or_market,
            side=signal.side,
            qty=qty,
            limit_price=signal.price,
            notional_usd=notional,
            mode=mode,  # type: ignore[arg-type]
            client_order_id=coid,
            signal_key=signal.signal_key,
            quote_age_s=signal.quote_age_s,
            meta=dict(signal.meta),
        )

    def _apply_fill_to_position(
        self,
        *,
        strategy: str,
        lane: str,
        symbol: str,
        mode: Mode,
        side: Literal["buy", "sell"],
        qty: float,
        price: float,
        fee_usd: float,
    ) -> float:
        """Apply fill to position ledger. Returns realized PnL for this fill."""
        pos = repos.get_exec_position(self.conn, strategy, symbol, mode)
        cur_qty = float(pos["qty"]) if pos else 0.0
        avg = float(pos["avg_price"]) if pos else 0.0
        realized = float(pos["realized_pnl_usd"]) if pos else 0.0
        if side == "buy":
            fill_realized = -fee_usd
            new_qty = cur_qty + qty
            new_avg = ((avg * cur_qty) + price * qty) / new_qty if new_qty else 0.0
            repos.upsert_exec_position(
                self.conn,
                strategy=strategy,
                lane=lane,
                symbol_or_market=symbol,
                mode=mode,
                side="long" if new_qty > 0 else "flat",
                qty=new_qty,
                avg_price=new_avg,
                realized_pnl_usd=realized + fill_realized,
            )
            return fill_realized

        fill_realized = (price - avg) * qty - fee_usd
        new_qty = max(0.0, cur_qty - qty)
        repos.upsert_exec_position(
            self.conn,
            strategy=strategy,
            lane=lane,
            symbol_or_market=symbol,
            mode=mode,
            side="long" if new_qty > 0 else "flat",
            qty=new_qty,
            avg_price=avg if new_qty > 0 else avg,
            realized_pnl_usd=realized + fill_realized,
        )
        return fill_realized

    def process_signal(self, signal: Signal, *, force_mode: Mode | None = None) -> dict[str, Any]:
        controls = self._ensure_controls(signal.strategy, signal.lane)
        # DB mode=off always wins; force_mode must not revive a paused strategy.
        if controls.mode == "off":
            return {"status": "skipped", "reason": "mode_off"}
        mode: Mode = force_mode or controls.mode  # type: ignore[assignment]
        if mode == "off":
            return {"status": "skipped", "reason": "mode_off"}

        if mode == "live":
            gate = check_live_gate(
                self.conn,
                strategy=signal.strategy,
                settings=self.settings,
                db_mode=controls.mode,
            )
            if not gate.allow:
                mode = "paper"
                logger.warning("live gate failed (%s); falling back to paper", gate.reason)

        intent = self._signal_to_intent(signal, mode, controls)

        existing = repos.find_exec_order_by_client_id(self.conn, intent.client_order_id)
        if existing:
            return {
                "status": "duplicate",
                "order_id": existing["id"],
                "client_order_id": intent.client_order_id,
            }

        positions = self._positions(signal.strategy, mode)
        today_pnl = repos.today_exec_pnl(self.conn, signal.strategy, mode)
        last_age = repos.last_order_age_seconds(
            self.conn, signal.strategy, signal.symbol_or_market, mode
        )
        max_event = None
        if intent.meta.get("event_key"):
            max_event = controls.bankroll_usd * self.settings.max_unresolved_exposure_pct
        decision = risk_check(
            intent,
            max_event_usd=max_event,
            controls=controls if controls.mode == mode else ExecControls(
                strategy=controls.strategy,
                lane=controls.lane,
                mode=mode,  # type: ignore[arg-type]
                halted=controls.halted,
                halt_reason=controls.halt_reason,
                daily_loss_limit_usd=controls.daily_loss_limit_usd,
                max_order_usd=controls.max_order_usd,
                max_open_positions=controls.max_open_positions,
                bankroll_usd=controls.bankroll_usd,
                symbol_whitelist=controls.symbol_whitelist,
                cooldown_seconds=controls.cooldown_seconds,
            ),
            positions=positions,
            today_pnl=today_pnl,
            last_order_age_s=last_age,
        )
        if not decision.ok:
            order_id = repos.insert_exec_order(
                self.conn,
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
                signal_json={"signal_key": signal.signal_key, **signal.meta},
            )
            if decision.reason == "daily_loss_limit":
                repos.halt_exec_strategy(self.conn, signal.strategy, reason="daily_loss_limit")
            self.conn.commit()
            return {"status": "rejected", "reason": decision.reason, "order_id": order_id}

        order_id = repos.insert_exec_order(
            self.conn,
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
            signal_json={"signal_key": signal.signal_key, **signal.meta},
        )
        # Persist pending before venue call so a later rollback cannot erase a real fill.
        self.conn.commit()

        if mode == "live":
            if self.live is None:
                self.live = BinanceLiveAdapter(self.settings)
            result = self.live.place(intent)
        else:
            result = self.paper.place(intent)

        if result.status == "rejected":
            repos.update_exec_order_status(
                self.conn, order_id, status="rejected", reject_reason=result.reject_reason
            )
            self.conn.commit()
            return {"status": "rejected", "reason": result.reject_reason, "order_id": order_id}

        repos.update_exec_order_status(
            self.conn,
            order_id,
            status="filled" if result.status == "filled" else "submitted",
            venue_order_id=result.venue_order_id,
        )
        if result.status == "filled":
            fill_realized = self._apply_fill_to_position(
                strategy=signal.strategy,
                lane=signal.lane,
                symbol=signal.symbol_or_market,
                mode=mode,
                side=signal.side,
                qty=result.qty,
                price=result.price,
                fee_usd=result.fee_usd,
            )
            repos.insert_exec_fill(
                self.conn,
                order_id=order_id,
                price=result.price,
                qty=result.qty,
                fee_usd=result.fee_usd,
                slippage_usd=result.slippage_usd,
                mode=mode,
                venue_fill_id=result.venue_fill_id,
                realized_pnl_usd=fill_realized,
            )
            # Keep legacy paper_* in sync for CRYPTO paper (one release)
            if mode == "paper" and signal.lane == "CRYPTO":
                pos = repos.get_exec_position(
                    self.conn, signal.strategy, signal.symbol_or_market, mode
                )
                if pos:
                    repos.upsert_paper_position(
                        self.conn,
                        symbol=signal.symbol_or_market,
                        side=pos["side"],
                        qty=float(pos["qty"]),
                        avg_price=float(pos["avg_price"]),
                        strategy=signal.strategy,
                        strategy_version=self.settings.strategy_version,
                    )
                repos.insert_paper_fill(
                    self.conn,
                    symbol=signal.symbol_or_market,
                    side=signal.side,
                    qty=result.qty,
                    price=result.price,
                    fee_usd=result.fee_usd,
                    slippage_usd=result.slippage_usd,
                    strategy=signal.strategy,
                    strategy_version=self.settings.strategy_version,
                )

        self.conn.commit()
        return {
            "status": result.status,
            "order_id": order_id,
            "mode": mode,
            "price": result.price,
            "qty": result.qty,
        }

    def collect_signals(self, strategy_alias: str) -> list[Signal]:
        control_name = strategy_control_name(strategy_alias)
        fn = resolve_strategy(strategy_alias)
        if control_name == "cex_ma_paper":
            positions = {
                p["symbol_or_market"]: p
                for p in repos.list_exec_positions(self.conn, strategy=control_name)
            }
            # Also merge legacy paper positions
            for sym in self.settings.paper_symbol_list:
                if sym not in positions:
                    legacy = repos.get_paper_position(self.conn, sym, control_name)
                    if legacy:
                        positions[sym] = {
                            "symbol_or_market": sym,
                            "qty": legacy["qty"],
                            "side": legacy["side"],
                        }
            return fn(settings=self.settings, positions=positions)
        if control_name == "pred_edge_paper":
            open_m = repos.list_open_pred_exec_markets(self.conn, control_name)
            exposure = repos.get_open_exposure_usd(self.conn)
            return fn(
                settings=self.settings,
                conn=self.conn,
                open_markets=open_m,
                open_exposure_usd=exposure,
            )
        return fn(settings=self.settings)

    def run_strategy(
        self, strategy_alias: str, *, force_mode: Mode | None = None
    ) -> dict[str, Any]:
        detail: dict[str, Any] = {
            "strategy": strategy_alias,
            "signals": 0,
            "fills": 0,
            "rejects": 0,
        }
        signals = self.collect_signals(strategy_alias)
        detail["signals"] = len(signals)
        for sig in signals:
            result = self.process_signal(sig, force_mode=force_mode)
            if result.get("status") == "filled":
                detail["fills"] += 1
            elif result.get("status") == "rejected":
                detail["rejects"] += 1
            logger.info("exec %s → %s", sig.signal_key, result)
        return detail
