from __future__ import annotations

from datetime import UTC, datetime, timedelta

import psycopg

from fathom.core.config import Settings
from fathom.exec.types import Signal
from fathom.portfolio.sizer import SizerConfig, size_probability
from fathom.strategy.context import DictFeatures, StrategyContext
from fathom.strategy.marketdata import MemoryMarketData
from fathom.strategy.registry import version_for
from fathom.strategy.view import View


class PredEdgeStrategy:
    """Emit a probability view per forecast. No SQL and no position sizing."""

    name = "pred_edge_paper"
    version = "v0.1.0"
    lane = "PRED"
    cadence = timedelta(hours=1)

    def on_tick(self, ctx: StrategyContext) -> list[View]:
        rows = ctx.features.get("pred_forecasts") or []
        out: list[View] = []
        for row in rows:
            market_id = str(row["market_id"])
            venue = str(row["venue"])
            p = float(row["p"])
            m = float(row["m"])
            out.append(
                View(
                    instrument=f"{venue}:{market_id}",
                    kind="probability",
                    value=p,
                    confidence=float(row.get("confidence") or 1.0),
                    event_key=str(row.get("event_key") or market_id),
                    meta={
                        "forecast_id": int(row["forecast_id"]),
                        "venue": venue,
                        "market_id": market_id,
                        "p": p,
                        "m": m,
                        "liquidity": row.get("liquidity"),
                        "spread": row.get("spread"),
                        "hours_to_end": row.get("hours_to_end"),
                        "question": row.get("question") or "",
                    },
                )
            )
        return out


def _load_forecast_rows(conn: psycopg.Connection) -> list[dict]:
    return conn.execute(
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


def collect_pred_edge_signals(
    *,
    settings: Settings,
    conn: psycopg.Connection,
    open_markets: set[str] | None = None,
    open_exposure_usd: float = 0.0,
) -> list[Signal]:
    """Compatibility shell: load forecasts, ask the strategy, size with the shared sizer."""
    open_markets = open_markets or set()
    rows = [dict(row) for row in _load_forecast_rows(conn)]
    ctx = StrategyContext(
        now=datetime.now(UTC),
        data=MemoryMarketData(),
        positions={},
        features=DictFeatures({"pred_forecasts": rows}),
    )
    config = SizerConfig.from_settings(settings)
    event_used: dict[str, float] = {}
    out: list[Signal] = []
    for view in PredEdgeStrategy().on_tick(ctx):
        market_id = str(view.meta["market_id"])
        if market_id in open_markets:
            continue
        event_key = view.event_key or market_id
        decision = size_probability(
            view,
            config=config,
            open_exposure_usd=open_exposure_usd,
            event_exposure_usd=event_used.get(event_key, 0.0),
        )
        if not decision.allow or decision.target is None:
            continue
        event_used[event_key] = event_used.get(event_key, 0.0) + decision.size_usd
        m = float(view.meta["m"])
        out.append(
            Signal(
                strategy="pred_edge_paper",
                lane="PRED",
                venue=str(view.meta["venue"]),
                symbol_or_market=market_id,
                target="yes",
                side="buy",
                price=decision.limit_price,
                qty=decision.qty,
                notional_usd=decision.size_usd,
                signal_key=f"pred_edge:{market_id}:f{view.meta['forecast_id']}",
                quote_age_s=0.0,
                meta={
                    "forecast_id": int(view.meta["forecast_id"]),
                    "p": float(view.meta["p"]),
                    "m": m,
                    "edge": float(view.meta["p"]) - m,
                    "question": view.meta["question"],
                    "event_key": event_key,
                    "strategy_version": version_for("pred_edge"),
                },
            )
        )
    return out
