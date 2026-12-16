from __future__ import annotations

from datetime import timedelta

from fathom.strategy.context import StrategyContext
from fathom.strategy.view import View


def carry_on(funding_rate: float, threshold: float) -> bool:
    """Positive funding: spot long plus perp short. Record the view, do not place the perp."""
    return funding_rate > threshold


class FundingCarryStrategy:
    name = "crypto_funding_carry"
    version = "v0.1.0"
    lane = "CRYPTO"
    cadence = timedelta(hours=8)

    def __init__(self, symbols: list[str], *, threshold: float = 0.0001) -> None:
        self.symbols = symbols
        self.threshold = threshold

    def on_tick(self, ctx: StrategyContext) -> list[View]:
        rows = ctx.features.get("funding_rates") or []
        by_symbol = {str(row["symbol"]): float(row["rate"]) for row in rows}
        out: list[View] = []
        for symbol in self.symbols:
            rate = by_symbol.get(symbol)
            if rate is None or not carry_on(rate, self.threshold):
                continue
            out.append(
                View(
                    instrument=f"binance:{symbol}",
                    kind="alert",
                    value=rate,
                    event_key=symbol,
                    meta={
                        "symbol": symbol,
                        "funding_rate": rate,
                        "legs": "spot_long_perp_short",
                        "record_only": True,
                    },
                )
            )
        return out
