from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any, Literal

import psycopg

from fathom.core.config import Settings
from fathom.db import repos
from fathom.exec.adapters.binance_live import BinanceLiveAdapter
from fathom.exec.adapters.paper import PaperAdapter
from fathom.exec.idempotency import client_order_id
from fathom.exec.live_gate import check_live_gate
from fathom.exec.order_manager import RETRYABLE_REJECTIONS, submit_intent
from fathom.exec.quotes import QuoteError, QuoteProvider, price_intent
from fathom.exec.strategies import resolve_strategy, strategy_control_name
from fathom.exec.types import (
    ExecControls,
    Mode,
    OrderIntent,
    PositionView,
    Signal,
)
from fathom.portfolio.risk import MAX_QUOTE_AGE_S
from fathom.strategy.view import View

logger = logging.getLogger("fathom.exec")


def _parse_controls(row: dict[str, Any]) -> ExecControls:
    wl = tuple(
        s.strip().upper() for s in str(row.get("symbol_whitelist") or "").split(",") if s.strip()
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
        paper_max_order_usd=(
            float(row["paper_max_order_usd"])
            if row.get("paper_max_order_usd") is not None
            else (50.0 if str(row["strategy"]) == "crypto_tsmom_daily" else None)
        ),
    )


class ExecutionEngine:
    def __init__(
        self,
        conn: psycopg.Connection,
        settings: Settings,
        *,
        paper: PaperAdapter | None = None,
        live: BinanceLiveAdapter | None = None,
        store: Any | None = None,
        quotes: Any | None = None,
    ) -> None:
        self.conn = conn
        self.settings = settings
        self.paper = paper or PaperAdapter(settings)
        self.live = live
        self.store = store if store is not None else repos
        self.quotes = quotes if quotes is not None else QuoteProvider(settings)

    def _ensure_controls(self, strategy: str, lane: str) -> ExecControls:
        row = self.store.get_exec_controls(self.conn, strategy)
        if row is None:
            self.store.upsert_exec_controls(
                self.conn,
                strategy=strategy,
                lane=lane,
                mode="paper",
                max_order_usd=(
                    self.settings.exec_live_max_order_usd
                    if lane == "CRYPTO"
                    else self.settings.pred_edge_max_notional_usd
                ),
                bankroll_usd=(200.0 if lane == "CRYPTO" else self.settings.bankroll_usd),
                daily_loss_limit_usd=20.0 if lane == "CRYPTO" else 25.0,
                symbol_whitelist=(
                    ",".join(self.settings.paper_symbol_list) if lane == "CRYPTO" else ""
                ),
            )
            row = self.store.get_exec_controls(self.conn, strategy)
            assert row is not None
        return _parse_controls(row)

    def _positions(self, strategy: str, mode: Mode) -> list[PositionView]:
        rows = self.store.list_exec_positions(self.conn, strategy=strategy, mode=mode)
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
            if r["mode"] == mode and r["strategy"] == strategy
        ]

    def _controls_for_mode(self, controls: ExecControls, mode: Mode) -> ExecControls:
        if mode == "paper" and controls.paper_max_order_usd is not None:
            return replace(controls, max_order_usd=controls.paper_max_order_usd)
        if mode == "live" and controls.lane == "CRYPTO":
            return replace(
                controls,
                max_order_usd=min(controls.max_order_usd, self.settings.exec_live_max_order_usd),
            )
        return controls

    def _signal_to_intent(self, signal: Signal, mode: Mode, controls: ExecControls) -> OrderIntent:
        qty = signal.qty or 0.0
        notional = signal.notional_usd or (qty * signal.price)
        # Cap buy notional by control max_order for CRYPTO live/paper safety
        if signal.side == "buy" and notional > controls.max_order_usd:
            notional = controls.max_order_usd
            qty = notional / signal.price if signal.price else 0.0
        coid = client_order_id(
            signal.strategy,
            f"live|{signal.signal_key}" if mode == "live" else signal.signal_key,
        )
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
        meta: dict[str, Any] | None = None,
    ) -> float:
        """Apply fill to position ledger. Returns realized PnL for this fill."""
        realized_fill = self._write_fill_position(
            strategy=strategy,
            lane=lane,
            symbol=symbol,
            mode=mode,
            side=side,
            qty=qty,
            price=price,
            fee_usd=fee_usd,
        )
        if meta and isinstance(meta.get("trend_target"), dict):
            from fathom.exec.strategies.tsmom import blend_components

            pos = self.store.get_exec_position(self.conn, strategy, symbol, mode)
            actual = float(pos["qty"]) if pos else 0.0
            rules = None
            if lane == "CRYPTO":
                from fathom.exec.market_rules import MarketRulesError, rules_for

                try:
                    rules = rules_for(symbol)
                except MarketRulesError:
                    rules = None
            components = blend_components(
                {k: float(v) for k, v in (meta.get("trend_before") or {}).items()},
                {k: float(v) for k, v in meta["trend_target"].items()},
                actual,
                rules=rules,
                price=price,
            )
            if hasattr(self.store, "set_trend_components"):
                self.store.set_trend_components(self.conn, strategy, symbol, mode, components)
        return realized_fill

    def _write_fill_position(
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
        pos = self.store.get_exec_position(self.conn, strategy, symbol, mode)
        cur_qty = float(pos["qty"]) if pos else 0.0
        avg = float(pos["avg_price"]) if pos else 0.0
        realized = float(pos["realized_pnl_usd"]) if pos else 0.0
        if side == "buy":
            fill_realized = -fee_usd
            new_qty = cur_qty + qty
            new_avg = ((avg * cur_qty) + price * qty) / new_qty if new_qty else 0.0
            self.store.upsert_exec_position(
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
        self.store.upsert_exec_position(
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

        source_mode = signal.meta.get("position_mode")
        if source_mode is not None and source_mode != mode:
            return {"status": "skipped", "reason": "position_mode_mismatch"}

        if mode == "live":
            gate = check_live_gate(
                self.conn,
                strategy=signal.strategy,
                settings=self.settings,
                db_mode=controls.mode,
                side=signal.side,
            )
            if not gate.allow:
                logger.warning("live gate failed (%s); skipping signal", gate.reason)
                return {"status": "skipped", "reason": f"live_gate:{gate.reason}"}
            if signal.lane != "CRYPTO":
                return {"status": "skipped", "reason": "live_venue_unsupported"}
            from fathom.exec.safety import check_cumulative_loss

            try:
                stopped = check_cumulative_loss(
                    self.conn,
                    self.settings,
                    self.store,
                    signal.strategy,
                    quotes=self.quotes,
                )
            except QuoteError as exc:
                if signal.side == "buy":
                    return {"status": "rejected", "reason": exc.reason}
                stopped = False
            if stopped:
                controls = self._ensure_controls(signal.strategy, signal.lane)
            if self.store is repos:
                from fathom.exec.reconcile import reconcile_live_crypto

                if self.live is None:
                    self.live = BinanceLiveAdapter(self.settings)
                rec = reconcile_live_crypto(
                    self.conn, strategy=signal.strategy, adapter=self.live
                )
                if not rec.ok:
                    return {
                        "status": (
                            "unknown" if rec.reason == "unresolved_live_order" else "rejected"
                        ),
                        "reason": f"reconcile:{rec.reason}",
                    }
                controls = self._ensure_controls(signal.strategy, signal.lane)

        controls = self._controls_for_mode(controls, mode)
        intent = self._signal_to_intent(signal, mode, controls)
        existing = self.store.find_exec_order_by_client_id(self.conn, intent.client_order_id)
        if (
            existing
            and existing.get("status") == "rejected"
            and hasattr(self.store, "latest_exec_order_for_signal")
        ):
            latest = self.store.latest_exec_order_for_signal(
                self.conn, signal.strategy, signal.signal_key, mode
            )
            if latest:
                existing = latest
        retryable = bool(
            existing
            and existing.get("status") == "rejected"
            and (intent.side == "sell" or existing.get("reject_reason") in RETRYABLE_REJECTIONS)
        )
        if existing and not retryable:
            return {
                "status": "duplicate",
                "order_id": existing["id"],
                "client_order_id": intent.client_order_id,
            }
        if signal.quote_age_s > MAX_QUOTE_AGE_S:
            return submit_intent(self, intent, signal, mode, controls, self.store)
        try:
            quote = self.quotes.fetch(intent.lane, intent.venue, intent.symbol_or_market)
            intent = price_intent(intent, quote, self.settings)
        except QuoteError as exc:
            return {"status": "rejected", "reason": exc.reason}
        return submit_intent(self, intent, signal, mode, controls, self.store)

    def collect_signals(
        self, strategy_alias: str, *, force_mode: Mode | None = None
    ) -> list[Signal]:
        control_name = strategy_control_name(strategy_alias)
        fn = resolve_strategy(strategy_alias)
        mode = force_mode
        if mode is None:
            row = self.store.get_exec_controls(self.conn, control_name)
            mode = "live" if row and row.get("mode") == "live" else "paper"
        if mode == "off":
            return []

        def tagged(signals: list[Any]) -> list[Any]:
            return [
                replace(s, meta={**s.meta, "position_mode": mode})
                if isinstance(s, Signal)
                else s
                for s in signals
            ]

        if control_name == "cex_ma_paper":
            positions = {
                p["symbol_or_market"]: p
                for p in self.store.list_exec_positions(
                    self.conn, strategy=control_name, mode=mode
                )
            }
            # Legacy positions belong only to paper trading.
            if mode == "paper":
                for sym in self.settings.paper_symbol_list:
                    if sym not in positions:
                        legacy = self.store.get_paper_position(self.conn, sym, control_name)
                        if legacy:
                            positions[sym] = {
                                "symbol_or_market": sym,
                                "qty": legacy["qty"],
                                "side": legacy["side"],
                            }
            return tagged(fn(settings=self.settings, positions=positions))
        if control_name == "crypto_tsmom_daily":
            positions = {
                p["symbol_or_market"]: p
                for p in self.store.list_exec_positions(
                    self.conn, strategy=control_name, mode=mode
                )
            }
            return tagged(fn(settings=self.settings, positions=positions))
        if control_name == "pred_edge_paper":
            if mode != "paper":
                return []
            open_m = self.store.list_open_pred_exec_markets(self.conn, control_name)
            exposure = self.store.get_open_exposure_usd(self.conn)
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
            "recorded": 0,
        }
        signals = self.collect_signals(strategy_alias, force_mode=force_mode)
        detail["signals"] = len(signals)
        for sig in signals:
            if getattr(sig, "kind", None) == "alert" or (
                isinstance(sig, View) and sig.meta.get("record_only")
            ):
                detail["recorded"] += 1
                continue
            if isinstance(sig, View):
                continue
            if sig.strategy == "cex_ma_paper" and sig.side == "buy":
                continue
            result = self.process_signal(sig, force_mode=force_mode)
            if result.get("status") == "filled":
                detail["fills"] += 1
            elif result.get("status") == "rejected":
                detail["rejects"] += 1
            if (
                result.get("reason") in RETRYABLE_REJECTIONS
                or result.get("status") == "unknown"
                or (sig.side == "sell" and result.get("status") == "partial")
            ):
                detail["retry"] = True
            logger.info("exec %s → %s", sig.signal_key, result)
        return detail
