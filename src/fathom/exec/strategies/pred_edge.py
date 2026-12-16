from __future__ import annotations

import psycopg

from fathom.core.config import Settings
from fathom.exec.types import Signal
from fathom.risk.sizing import evaluate_risk


def collect_pred_edge_signals(
    *,
    settings: Settings,
    conn: psycopg.Connection,
    open_markets: set[str] | None = None,
) -> list[Signal]:
    """Emit at most one buy-YES signal per market when edge ≥ threshold."""
    open_markets = open_markets or set()
    rows = conn.execute(
        """
        SELECT DISTINCT ON (f.venue, f.market_id)
          f.id AS forecast_id,
          f.venue,
          f.market_id,
          f.p,
          f.m,
          c.liquidity,
          c.spread,
          c.hours_to_end,
          c.question
        FROM forecasts f
        LEFT JOIN LATERAL (
          SELECT liquidity, spread, hours_to_end, question
          FROM candidates c
          WHERE c.venue = f.venue AND c.market_id = f.market_id
          ORDER BY c.created_at DESC
          LIMIT 1
        ) c ON TRUE
        ORDER BY f.venue, f.market_id, f.created_at DESC
        """
    ).fetchall()

    edge_min = settings.pred_edge_min
    out: list[Signal] = []
    for row in rows:
        market_id = str(row["market_id"])
        if market_id in open_markets:
            continue
        p = float(row["p"])
        m = float(row["m"])
        edge = p - m
        if edge < edge_min:
            continue
        spread = row["spread"]
        if spread is not None and float(spread) > settings.max_spread:
            continue
        liq = row["liquidity"]
        if liq is not None and float(liq) < settings.min_liquidity:
            continue
        hours = row["hours_to_end"]
        if hours is None or float(hours) < settings.pred_edge_min_hours:
            continue

        risk = evaluate_risk(
            p=p,
            market_price=m,
            bankroll_usd=settings.bankroll_usd,
            open_exposure_usd=0.0,
            kelly_fraction=settings.kelly_fraction,
            max_risk_per_trade_pct=settings.max_risk_per_trade_pct,
            max_total_exposure_pct=settings.max_total_exposure_pct,
            max_unresolved_exposure_pct=settings.max_unresolved_exposure_pct,
        )
        if not risk.allow or risk.size_usd <= 0:
            continue
        notional = min(risk.size_usd, settings.pred_edge_max_notional_usd)
        qty = notional / m if m > 0 else 0.0
        out.append(
            Signal(
                strategy="pred_edge_paper",
                lane="PRED",
                venue=str(row["venue"]),
                symbol_or_market=market_id,
                target="yes",
                side="buy",
                price=m,
                qty=qty,
                notional_usd=notional,
                signal_key=f"pred_edge:{market_id}:f{row['forecast_id']}",
                quote_age_s=0.0,
                meta={
                    "forecast_id": int(row["forecast_id"]),
                    "p": p,
                    "m": m,
                    "edge": edge,
                    "question": row["question"] or "",
                },
            )
        )
    return out
