from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

SignalKind = Literal["volume_spike", "price_move", "new_pool", "buy_pressure"]


@dataclass(frozen=True)
class ChainSignal:
    kind: SignalKind
    score: float
    reason: str


def score_pair(
    pair: dict[str, Any],
    *,
    min_liquidity: float = 50_000.0,
    volume_spike_ratio: float = 3.0,
    price_move_m5_pct: float = 8.0,
    buy_pressure_ratio: float = 2.0,
    new_pool_hours: float = 24.0,
    now: datetime | None = None,
) -> list[ChainSignal]:
    """Return zero or more signals for a DexScreener-normalized pair dict."""
    liq = _f(pair.get("liquidity_usd"))
    if liq is None or liq < min_liquidity:
        return []

    out: list[ChainSignal] = []
    vol_h1 = _f(pair.get("volume_h1")) or 0.0
    vol_h24 = _f(pair.get("volume_h24")) or 0.0
    hourly_avg = vol_h24 / 24.0 if vol_h24 > 0 else 0.0
    if hourly_avg > 0 and vol_h1 / hourly_avg >= volume_spike_ratio:
        ratio = vol_h1 / hourly_avg
        out.append(
            ChainSignal(
                kind="volume_spike",
                score=round(ratio, 2),
                reason=f"vol x{ratio:.1f} vs 24h avg",
            )
        )

    ch_m5 = _f(pair.get("price_change_m5"))
    if ch_m5 is not None and abs(ch_m5) >= price_move_m5_pct:
        out.append(
            ChainSignal(
                kind="price_move",
                score=round(abs(ch_m5), 2),
                reason=f"m5 {ch_m5:+.1f}%",
            )
        )

    created = pair.get("pair_created_at")
    if isinstance(created, datetime):
        ref = now or datetime.now(UTC)
        if created.tzinfo is None:
            created = created.replace(tzinfo=UTC)
        age_h = (ref - created).total_seconds() / 3600.0
        if 0 <= age_h <= new_pool_hours:
            out.append(
                ChainSignal(
                    kind="new_pool",
                    score=round(max(0.0, new_pool_hours - age_h), 2),
                    reason=f"new pool {age_h:.1f}h",
                )
            )

    buys = _i(pair.get("txns_h1_buys")) or 0
    sells = _i(pair.get("txns_h1_sells")) or 0
    if sells > 0 and buys / sells >= buy_pressure_ratio:
        ratio = buys / sells
        out.append(
            ChainSignal(
                kind="buy_pressure",
                score=round(ratio, 2),
                reason=f"buys/sells {ratio:.1f}x (1h)",
            )
        )
    elif sells == 0 and buys >= 10:
        out.append(
            ChainSignal(
                kind="buy_pressure",
                score=float(buys),
                reason=f"buys {buys} sells 0 (1h)",
            )
        )

    return out


def _f(v: Any) -> float | None:
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _i(v: Any) -> int | None:
    if v is None:
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None
