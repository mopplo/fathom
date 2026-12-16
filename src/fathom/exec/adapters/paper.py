from __future__ import annotations

from fathom.core.config import Settings
from fathom.exec.fill_sim import BookLevel, simulate_fill
from fathom.exec.types import OrderIntent, OrderResult


def _levels(raw: object) -> list[BookLevel]:
    out: list[BookLevel] = []
    if not isinstance(raw, list):
        return out
    for row in raw:
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            continue
        out.append(BookLevel(price=float(row[0]), qty=float(row[1])))
    return out


class PaperAdapter:
    """Simulate fills against the intent book, or with fixed slippage when there is none."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def place(self, intent: OrderIntent) -> OrderResult:
        book = intent.meta.get("book") if isinstance(intent.meta.get("book"), dict) else {}
        sim = simulate_fill(
            side=intent.side,
            qty=intent.qty,
            limit_price=intent.limit_price,
            fee_rate=self.settings.paper_fee_rate,
            slippage_bps=self.settings.paper_slippage_bps,
            bids=_levels(book.get("bids")),
            asks=_levels(book.get("asks")),
        )
        if sim.status == "rejected":
            return OrderResult(
                status="rejected",
                reject_reason=sim.reject_reason,
                fill_model=sim.fill_model,
                raw={"quote_snapshot": sim.quote_snapshot or {}},
            )
        return OrderResult(
            status=sim.status,
            price=sim.price,
            qty=sim.qty,
            fee_usd=sim.fee_usd,
            slippage_usd=sim.slippage_usd,
            venue_order_id=f"paper:{intent.client_order_id[:16]}",
            venue_fill_id=f"paper-fill:{intent.client_order_id[:16]}",
            fill_model=sim.fill_model,
            raw={"quote_snapshot": sim.quote_snapshot or {}},
        )
