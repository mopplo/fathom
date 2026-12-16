from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from fathom.exec.costs import apply_fill_costs

Side = Literal["buy", "sell"]


@dataclass(frozen=True)
class BookLevel:
    price: float
    qty: float


@dataclass(frozen=True)
class SimFill:
    status: Literal["filled", "partial", "rejected"]
    price: float
    qty: float
    fee_usd: float
    slippage_usd: float
    fill_model: str
    reject_reason: str = ""
    quote_snapshot: dict | None = None


def _levels(raw: list[BookLevel] | None, *, descending: bool) -> list[BookLevel]:
    levels = [lv for lv in (raw or []) if lv.qty > 0 and lv.price > 0]
    return sorted(levels, key=lambda lv: lv.price, reverse=descending)


def simulate_fill(
    *,
    side: Side,
    qty: float,
    limit_price: float,
    fee_rate: float,
    slippage_bps: float,
    bids: list[BookLevel] | None = None,
    asks: list[BookLevel] | None = None,
) -> SimFill:
    """Walk the book. With no book, fall back to a fixed slippage fill."""
    book_side = asks if side == "buy" else bids
    if not book_side:
        fill, fee, slip = apply_fill_costs(
            side=side,
            price=limit_price,
            qty=qty,
            fee_rate=fee_rate,
            slippage_bps=slippage_bps,
        )
        return SimFill(
            status="filled",
            price=fill,
            qty=qty,
            fee_usd=fee,
            slippage_usd=slip,
            fill_model="fixed",
            quote_snapshot={"model": "fixed", "limit_price": limit_price},
        )

    levels = _levels(book_side, descending=(side == "sell"))
    snapshot = {
        "model": "book",
        "bids": [[lv.price, lv.qty] for lv in _levels(bids, descending=True)],
        "asks": [[lv.price, lv.qty] for lv in _levels(asks, descending=False)],
    }
    remaining = qty
    cost = 0.0
    filled = 0.0
    for level in levels:
        if side == "buy" and level.price > limit_price + 1e-12:
            break
        if side == "sell" and level.price + 1e-12 < limit_price:
            break
        take = min(remaining, level.qty)
        cost += take * level.price
        filled += take
        remaining -= take
        if remaining <= 1e-12:
            break

    if filled <= 1e-12:
        return SimFill(
            status="rejected",
            price=0.0,
            qty=0.0,
            fee_usd=0.0,
            slippage_usd=0.0,
            fill_model="book",
            reject_reason="book_insufficient",
            quote_snapshot=snapshot,
        )

    vwap = cost / filled
    fee = vwap * filled * fee_rate
    slip = abs(vwap - limit_price) * filled
    status: Literal["filled", "partial"] = "filled" if remaining <= 1e-9 else "partial"
    return SimFill(
        status=status,
        price=vwap,
        qty=filled,
        fee_usd=fee,
        slippage_usd=slip,
        fill_model="book",
        quote_snapshot=snapshot,
    )
