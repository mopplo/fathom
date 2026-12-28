from __future__ import annotations

from datetime import UTC, datetime, timedelta

import psycopg

from fathom.adapters.categories import CATEGORIES
from fathom.core.config import Settings
from fathom.core.fees import polymarket_fee_rate
from fathom.exec.types import Signal
from fathom.portfolio.sizer import SizerConfig, size_probability
from fathom.research.calibration import (
    CalibrationProfile,
    build_calibration_profile,
    shrink_probability,
)
from fathom.research.prompts import prompt_version_for
from fathom.research.stop import pred_stop_decision
from fathom.strategy.context import DictFeatures, StrategyContext
from fathom.strategy.marketdata import MemoryMarketData
from fathom.strategy.registry import version_for
from fathom.strategy.view import View


class PredEdgeStrategy:
    """Emit a calibrated probability view per forecast. No SQL and no position sizing."""

    name = "pred_edge_paper"
    version = "v0.1.0"
    lane = "PRED"
    cadence = timedelta(hours=1)

    def on_tick(self, ctx: StrategyContext) -> list[View]:
        rows = ctx.features.get("pred_forecasts") or []
        profile: CalibrationProfile | None = ctx.features.get("pred_calibration")
        out: list[View] = []
        for row in rows:
            market_id = str(row["market_id"])
            venue = str(row["venue"])
            p_raw = float(row["p"])
            m = float(row["m"])
            category = str(row.get("category") or "")
            if category:
                category = category.strip().lower()
                if category not in CATEGORIES:
                    category = "other"
            w = profile.weight_for(category) if profile is not None else 0.0
            if w <= 0.0:
                continue
            p_cal = shrink_probability(p_raw, m, w)
            out.append(
                View(
                    instrument=f"{venue}:{market_id}",
                    kind="probability",
                    value=p_cal,
                    confidence=float(row.get("confidence") or 1.0),
                    event_key=str(row.get("event_key") or market_id),
                    meta={
                        "forecast_id": int(row["forecast_id"]),
                        "venue": venue,
                        "market_id": market_id,
                        "p": p_cal,
                        "p_raw": p_raw,
                        "shrinkage_w": w,
                        "m": m,
                        "category": category,
                        "polymarket_fee_rate": polymarket_fee_rate(row.get("fee_data")),
                        "liquidity": row.get("liquidity"),
                        "spread": row.get("spread"),
                        "hours_to_end": row.get("hours_to_end"),
                        "question": row.get("question") or "",
                    },
                )
            )
        return out


def _load_forecast_rows(conn: psycopg.Connection, prompt_version: str) -> list[dict]:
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
          c.question,
          m.category,
          jsonb_build_object(
            'feesEnabled', m.raw -> 'feesEnabled',
            'feeSchedule', m.raw -> 'feeSchedule'
          ) AS fee_data
        FROM forecasts f
        LEFT JOIN LATERAL (
          SELECT liquidity, spread, hours_to_end, question
          FROM candidates c
          WHERE c.venue = f.venue AND c.market_id = f.market_id
          ORDER BY c.created_at DESC
          LIMIT 1
        ) c ON TRUE
        LEFT JOIN markets m ON m.venue = f.venue AND m.market_id = f.market_id
        WHERE f.prompt_version = %(prompt_version)s
          AND f.created_at > NOW() - INTERVAL '24 hours'
          AND (m.end_time IS NULL OR m.end_time > NOW())
        ORDER BY f.venue, f.market_id, f.created_at DESC
        """,
        {"prompt_version": prompt_version},
    ).fetchall()


def _load_calibration_rows(
    conn: psycopg.Connection, prompt_version: str, model: str | None = None
) -> list[dict]:
    try:
        rows = conn.execute(
            """
            SELECT o.brier_ai, o.brier_market, m.category,
                   o.market_id, o.outcome, f.id AS forecast_id,
                   f.created_at AS forecast_created_at, f.prompt_version, f.model,
                   f.p, f.m, f.fee_rate, o.created_at AS settled_at,
                   COALESCE(s.spread, c.spread) AS spread,
                   CASE
                     WHEN s.raw -> 'feesEnabled' IS NOT NULL THEN jsonb_build_object(
                       'feesEnabled', s.raw -> 'feesEnabled',
                       'feeSchedule', s.raw -> 'feeSchedule')
                     ELSE jsonb_build_object(
                       'feesEnabled', m.raw -> 'feesEnabled',
                       'feeSchedule', m.raw -> 'feeSchedule')
                   END AS fee_data
            FROM outcomes o
            JOIN forecasts f ON f.id = o.forecast_id
            LEFT JOIN markets m ON m.venue = o.venue AND m.market_id = o.market_id
            LEFT JOIN market_snapshots s ON s.id = f.snapshot_id
            LEFT JOIN candidates c ON c.id = f.candidate_id
            WHERE f.prompt_version = %(prompt_version)s
              AND (%(model)s::text IS NULL OR f.model = %(model)s)
            """,
            {"prompt_version": prompt_version, "model": model},
        ).fetchall()
    except Exception:
        return []
    out: list[dict] = []
    for r in rows:
        if (
            isinstance(r, dict)
            and r.get("brier_ai") is not None
            and r.get("brier_market") is not None
        ):
            item = dict(r)
            cat = str(item.get("category") or "").strip().lower()
            if cat:
                item["category"] = cat if cat in CATEGORIES else "other"
            out.append(item)
    return out


def collect_pred_edge_signals(
    *,
    settings: Settings,
    conn: psycopg.Connection,
    open_markets: set[str] | None = None,
    open_exposure_usd: float = 0.0,
) -> list[Signal]:
    """Compatibility shell: load forecasts + calibration, shrink p toward m, then size."""
    open_markets = open_markets or set()
    prompt_version = prompt_version_for(settings.pred_prompt_variant)
    if prompt_version.endswith("-blind"):
        return []
    rows = [dict(row) for row in _load_forecast_rows(conn, prompt_version)]
    calibration_rows = _load_calibration_rows(
        conn, prompt_version, settings.pred_calibration_model or None
    )
    if pred_stop_decision(calibration_rows)["stopped"]:
        return []
    profile = build_calibration_profile(calibration_rows)
    ctx = StrategyContext(
        now=datetime.now(UTC),
        data=MemoryMarketData(),
        positions={},
        features=DictFeatures({"pred_forecasts": rows, "pred_calibration": profile}),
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
        open_exposure_usd += decision.size_usd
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
                    "p_raw": float(view.meta["p_raw"]),
                    "shrinkage_w": float(view.meta["shrinkage_w"]),
                    "m": m,
                    "edge": float(view.meta["p"]) - m,
                    "question": view.meta["question"],
                    "event_key": event_key,
                    "strategy_version": version_for("pred_edge"),
                },
            )
        )
    return out
