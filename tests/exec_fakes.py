"""In-memory stand-ins for engine unit tests (no real Postgres)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any


class FakeConn:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1


class FakeRepos:
    """Subset of fathom.db.repos used by ExecutionEngine."""

    def __init__(self) -> None:
        self.controls: dict[str, dict[str, Any]] = {}
        self.positions: dict[tuple[str, str, str], dict[str, Any]] = {}
        self.orders: list[dict[str, Any]] = []
        self.fills: list[dict[str, Any]] = []
        self.paper_positions: dict[tuple[str, str], dict[str, Any]] = {}
        self.paper_fills: list[dict[str, Any]] = []
        self.halt_calls: list[tuple[str, str]] = []
        self._order_id = 0
        self._fill_id = 0
        self.open_exposure_usd = 0.0

    def get_exec_controls(self, _conn: Any, strategy: str) -> dict[str, Any] | None:
        return self.controls.get(strategy)

    def upsert_exec_controls(
        self,
        _conn: Any,
        *,
        strategy: str,
        lane: str,
        mode: str = "paper",
        halted: bool = False,
        halt_reason: str = "",
        daily_loss_limit_usd: float = 5.0,
        max_order_usd: float = 10.0,
        max_open_positions: int = 3,
        bankroll_usd: float = 100.0,
        symbol_whitelist: str = "BTCUSDT,ETHUSDT",
        cooldown_seconds: int = 300,
    ) -> None:
        existing = self.controls.get(strategy, {})
        self.controls[strategy] = {
            **existing,
            "strategy": strategy,
            "lane": lane,
            "mode": mode,
            "halted": halted,
            "halt_reason": halt_reason,
            "daily_loss_limit_usd": daily_loss_limit_usd,
            "max_order_usd": max_order_usd,
            "max_open_positions": max_open_positions,
            "bankroll_usd": bankroll_usd,
            "symbol_whitelist": symbol_whitelist,
            "cooldown_seconds": cooldown_seconds,
        }

    def list_exec_positions(
        self, _conn: Any, *, strategy: str | None = None, mode: str | None = None
    ) -> list[dict[str, Any]]:
        out = list(self.positions.values())
        if strategy is not None:
            out = [p for p in out if p["strategy"] == strategy]
        if mode is not None:
            out = [p for p in out if p["mode"] == mode]
        return out

    def get_exec_position(
        self, _conn: Any, strategy: str, symbol_or_market: str, mode: str
    ) -> dict[str, Any] | None:
        return self.positions.get((strategy, symbol_or_market, mode))

    def upsert_exec_position(
        self,
        _conn: Any,
        *,
        strategy: str,
        lane: str,
        symbol_or_market: str,
        mode: str,
        side: str,
        qty: float,
        avg_price: float,
        realized_pnl_usd: float | None = None,
    ) -> None:
        key = (strategy, symbol_or_market, mode)
        prev = self.positions.get(key)
        realized = (
            float(prev["realized_pnl_usd"])
            if prev and realized_pnl_usd is None
            else (0.0 if realized_pnl_usd is None else float(realized_pnl_usd))
        )
        self.positions[key] = {
            "strategy": strategy,
            "lane": lane,
            "symbol_or_market": symbol_or_market,
            "mode": mode,
            "side": side,
            "qty": qty,
            "avg_price": avg_price,
            "realized_pnl_usd": realized,
        }

    def set_trend_components(
        self, _conn: Any, strategy: str, symbol: str, mode: str, components: dict[str, float]
    ) -> None:
        self.positions[(strategy, symbol, mode)]["trend_components"] = dict(components)

    def find_exec_order_by_client_id(
        self, _conn: Any, client_order_id: str
    ) -> dict[str, Any] | None:
        for o in self.orders:
            if o["client_order_id"] == client_order_id:
                return o
        return None

    def latest_exec_order_for_symbol(
        self, _conn: Any, strategy: str, symbol: str, mode: str
    ) -> dict[str, Any] | None:
        for o in reversed(self.orders):
            if (
                o["strategy"] == strategy
                and o["symbol_or_market"] == symbol
                and o["mode"] == mode
            ):
                return o
        return None

    def insert_exec_order(
        self,
        _conn: Any,
        *,
        client_order_id: str,
        strategy: str,
        lane: str,
        venue: str,
        symbol_or_market: str,
        side: str,
        qty: float,
        limit_price: float | None,
        notional_usd: float,
        mode: str,
        status: str,
        reject_reason: str = "",
        signal_json: dict[str, Any] | None = None,
        venue_order_id: str | None = None,
        strategy_version: str | None = None,
    ) -> int:
        self._order_id += 1
        row = {
            "id": self._order_id,
            "client_order_id": client_order_id,
            "strategy": strategy,
            "lane": lane,
            "venue": venue,
            "symbol_or_market": symbol_or_market,
            "side": side,
            "qty": qty,
            "limit_price": limit_price,
            "notional_usd": notional_usd,
            "mode": mode,
            "status": status,
            "reject_reason": reject_reason,
            "signal_json": signal_json or {},
            "venue_order_id": venue_order_id,
            "strategy_version": strategy_version or "",
            "created_at": datetime.now(UTC),
        }
        self.orders.append(row)
        return self._order_id

    def update_exec_order_status(
        self,
        _conn: Any,
        order_id: int,
        *,
        status: str,
        reject_reason: str = "",
        venue_order_id: str | None = None,
        filled_qty: float | None = None,
        fill_model: str | None = None,
        quote_snapshot: dict[str, Any] | None = None,
    ) -> None:
        for o in self.orders:
            if o["id"] == order_id:
                o["status"] = status
                o["reject_reason"] = reject_reason
                if venue_order_id is not None:
                    o["venue_order_id"] = venue_order_id
                if filled_qty is not None:
                    o["filled_qty"] = filled_qty
                if fill_model is not None:
                    o["fill_model"] = fill_model
                if quote_snapshot is not None:
                    o["quote_snapshot"] = quote_snapshot
                return

    def insert_exec_fill(
        self,
        _conn: Any,
        *,
        order_id: int,
        price: float,
        qty: float,
        fee_usd: float,
        slippage_usd: float,
        mode: str,
        venue_fill_id: str | None = None,
        realized_pnl_usd: float | None = None,
    ) -> int:
        self._fill_id += 1
        order = next(o for o in self.orders if o["id"] == order_id)
        row = {
            "id": self._fill_id,
            "order_id": order_id,
            "price": price,
            "qty": qty,
            "fee_usd": fee_usd,
            "slippage_usd": slippage_usd,
            "mode": mode,
            "venue_fill_id": venue_fill_id,
            "realized_pnl_usd": realized_pnl_usd,
            "created_at": datetime.now(UTC),
            "strategy": order["strategy"],
            "side": order["side"],
        }
        self.fills.append(row)
        return self._fill_id

    def today_exec_pnl(self, _conn: Any, strategy: str, mode: str) -> float:
        total = 0.0
        for f in self.fills:
            order = next(o for o in self.orders if o["id"] == f["order_id"])
            if order["strategy"] != strategy or order["mode"] != mode:
                continue
            if f.get("realized_pnl_usd") is not None:
                total += float(f["realized_pnl_usd"])
            else:
                # Legacy cashflow fallback (pre-fix)
                if order["side"] == "sell":
                    total += f["price"] * f["qty"] - f["fee_usd"]
                else:
                    total -= f["price"] * f["qty"] + f["fee_usd"]
        return total

    def last_order_age_seconds(
        self, _conn: Any, strategy: str, symbol_or_market: str, mode: str
    ) -> float | None:
        matches = [
            o
            for o in self.orders
            if o["strategy"] == strategy
            and o["symbol_or_market"] == symbol_or_market
            and o["mode"] == mode
            and o["status"] in ("filled", "submitted", "pending")
        ]
        if not matches:
            return None
        latest = max(matches, key=lambda o: o["created_at"])
        return (datetime.now(UTC) - latest["created_at"]).total_seconds()

    def halt_exec_strategy(self, _conn: Any, strategy: str, *, reason: str) -> None:
        self.halt_calls.append((strategy, reason))
        if strategy in self.controls:
            self.controls[strategy]["halted"] = True
            self.controls[strategy]["halt_reason"] = reason

    def upsert_paper_position(
        self,
        _conn: Any,
        *,
        symbol: str,
        side: str,
        qty: float,
        avg_price: float,
        strategy: str,
        strategy_version: str,
    ) -> None:
        self.paper_positions[(symbol, strategy)] = {
            "symbol": symbol,
            "side": side,
            "qty": qty,
            "avg_price": avg_price,
            "strategy": strategy,
            "strategy_version": strategy_version,
        }

    def insert_paper_fill(
        self,
        _conn: Any,
        *,
        symbol: str,
        side: str,
        qty: float,
        price: float,
        fee_usd: float,
        slippage_usd: float,
        strategy: str,
        strategy_version: str,
    ) -> int:
        self.paper_fills.append(
            {
                "symbol": symbol,
                "side": side,
                "qty": qty,
                "price": price,
                "fee_usd": fee_usd,
                "slippage_usd": slippage_usd,
                "strategy": strategy,
                "strategy_version": strategy_version,
            }
        )
        return len(self.paper_fills)

    def get_paper_position(self, _conn: Any, symbol: str, strategy: str) -> dict[str, Any] | None:
        return self.paper_positions.get((symbol, strategy))

    def get_open_exposure_usd(self, _conn: Any, venue: str | None = None) -> float:
        return float(self.open_exposure_usd)

    def list_open_pred_exec_markets(self, _conn: Any, strategy: str) -> set[str]:
        return {
            p["symbol_or_market"]
            for p in self.positions.values()
            if p["strategy"] == strategy
            and p["mode"] == "paper"
            and p["qty"] > 0
            and p["lane"] == "PRED"
        }
