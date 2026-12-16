from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class _Pos(Protocol):
    symbol_or_market: str
    qty: float
    avg_price: float


@dataclass(frozen=True)
class FillLot:
    strategy: str
    lane: str
    symbol: str
    mode: str
    side: str
    qty: float
    price: float
    fee_usd: float = 0.0


@dataclass(frozen=True)
class DerivedPosition:
    strategy: str
    lane: str
    symbol: str
    mode: str
    side: str
    qty: float
    avg_price: float
    realized_pnl_usd: float


def unrealized_pnl(positions: list[_Pos], marks: dict[str, float]) -> float:
    total = 0.0
    for pos in positions:
        if pos.qty <= 0:
            continue
        mark = marks.get(pos.symbol_or_market)
        if mark is None:
            continue
        total += (mark - pos.avg_price) * pos.qty
    return total


def derive_positions(fills: list[FillLot]) -> dict[tuple[str, str, str], DerivedPosition]:
    """Weighted-average positions from an ordered fill list. Cache can be rebuilt from this."""
    out: dict[tuple[str, str, str], DerivedPosition] = {}
    for fill in fills:
        key = (fill.strategy, fill.symbol, fill.mode)
        cur = out.get(key)
        qty = cur.qty if cur else 0.0
        avg = cur.avg_price if cur else 0.0
        realized = cur.realized_pnl_usd if cur else 0.0
        lane = fill.lane or (cur.lane if cur else "")
        if fill.side == "buy":
            fill_realized = -fill.fee_usd
            new_qty = qty + fill.qty
            new_avg = ((avg * qty) + fill.price * fill.qty) / new_qty if new_qty else 0.0
        else:
            fill_realized = (fill.price - avg) * fill.qty - fill.fee_usd
            new_qty = max(0.0, qty - fill.qty)
            new_avg = avg if new_qty > 0 else 0.0
        out[key] = DerivedPosition(
            strategy=fill.strategy,
            lane=lane,
            symbol=fill.symbol,
            mode=fill.mode,
            side="long" if new_qty > 0 else "flat",
            qty=new_qty,
            avg_price=new_avg,
            realized_pnl_usd=realized + fill_realized,
        )
    return out


def rebuild_positions(conn, repos) -> dict[str, int]:
    fills = [
        FillLot(
            strategy=str(row["strategy"]),
            lane=str(row.get("lane") or ""),
            symbol=str(row["symbol"]),
            mode=str(row["mode"]),
            side="buy" if str(row["side"]).lower() in ("buy", "yes", "long") else "sell",
            qty=float(row["qty"]),
            price=float(row["price"]),
            fee_usd=float(row.get("fee_usd") or 0),
        )
        for row in repos.list_fills_for_derive(conn)
    ]
    derived = derive_positions(fills)
    for pos in derived.values():
        repos.upsert_exec_position(
            conn,
            strategy=pos.strategy,
            lane=pos.lane or "CRYPTO",
            symbol_or_market=pos.symbol,
            mode=pos.mode,
            side=pos.side,
            qty=pos.qty,
            avg_price=pos.avg_price,
            realized_pnl_usd=pos.realized_pnl_usd,
        )
    return {"fills": len(fills), "positions": len(derived)}


def main() -> None:
    import logging

    from fathom.core.config import get_settings
    from fathom.db import repos
    from fathom.db.connection import connection

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = get_settings()
    with connection(settings) as conn:
        detail = rebuild_positions(conn, repos)
        conn.commit()
    logging.getLogger("fathom.ledger").info("rebuilt positions: %s", detail)
