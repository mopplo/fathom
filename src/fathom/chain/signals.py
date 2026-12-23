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


def forward_return(entry_price: float | None, mark_price: float | None) -> float | None:
    if entry_price is None or mark_price is None:
        return None
    if entry_price <= 0 or mark_price <= 0:
        return None
    return (float(mark_price) - float(entry_price)) / float(entry_price)


def summarize_signal_returns(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Aggregate count, evaluated sample counts, win rates, and mean returns per signal kind."""
    buckets: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        kind = str(row.get("kind") or "")
        if kind:
            buckets.setdefault(kind, []).append(row)

    out: dict[str, dict[str, Any]] = {}
    for kind, items in buckets.items():
        r1 = [float(x["ret_1h"]) for x in items if x.get("ret_1h") is not None]
        r4 = [float(x["ret_4h"]) for x in items if x.get("ret_4h") is not None]
        r24 = [float(x["ret_24h"]) for x in items if x.get("ret_24h") is not None]
        out[kind] = {
            "total": len(items),
            "n_1h": len(r1),
            "mean_ret_1h": (sum(r1) / len(r1)) if r1 else None,
            "win_rate_1h": (sum(1 for v in r1 if v > 0) / len(r1)) if r1 else None,
            "n_4h": len(r4),
            "mean_ret_4h": (sum(r4) / len(r4)) if r4 else None,
            "win_rate_4h": (sum(1 for v in r4 if v > 0) / len(r4)) if r4 else None,
            "n_24h": len(r24),
            "mean_ret_24h": (sum(r24) / len(r24)) if r24 else None,
            "win_rate_24h": (sum(1 for v in r24 if v > 0) / len(r24)) if r24 else None,
        }
    return out

