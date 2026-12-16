from __future__ import annotations

from fathom.core.config import Settings
from fathom.exec.costs import apply_fill_costs
from fathom.exec.types import OrderIntent, OrderResult


class PaperAdapter:
    """Simulate fills at the intent limit price with fee + slippage."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def place(self, intent: OrderIntent) -> OrderResult:
        fill, fee, slip_usd = apply_fill_costs(
            side=intent.side,
            price=intent.limit_price,
            qty=intent.qty,
            fee_rate=self.settings.paper_fee_rate,
            slippage_bps=self.settings.paper_slippage_bps,
        )
        # For buys, qty was sized on notional before costs; keep qty, worsen price.
        return OrderResult(
            status="filled",
            price=fill,
            qty=intent.qty,
            fee_usd=fee,
            slippage_usd=slip_usd,
            venue_order_id=f"paper:{intent.client_order_id[:16]}",
            venue_fill_id=f"paper-fill:{intent.client_order_id[:16]}",
        )
