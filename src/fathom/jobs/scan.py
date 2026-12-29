from __future__ import annotations

import json
import logging
import sys
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import httpx

from fathom.adapters.polymarket import PolymarketAdapter
from fathom.core.config import Settings, get_settings
from fathom.core.fees import polymarket_fee_rate
from fathom.db import repos
from fathom.db.connection import connect, connection
from fathom.exec.strategies.pred_edge import _load_calibration_rows
from fathom.notify.telegram import TelegramNotifier
from fathom.portfolio.sizer import SizerConfig, size_probability
from fathom.research.budget import BudgetBreaker
from fathom.research.calibration import build_calibration_profile, shrink_probability
from fathom.research.client import OpenCodeGoClient, is_openrouter_base
from fathom.research.price_markets import PriceContext, build_price_context
from fathom.research.prompts import (
    LLM_PROMPT_VERSIONS,
    PROMPT_VERSION,
    variant_for_market,
    with_market_context,
)
from fathom.research.stop import pred_stop_decision
from fathom.scan.filters import FilterConfig, classify_polymarket_candidate
from fathom.strategy.registry import version_for
from fathom.strategy.view import View

logger = logging.getLogger("fathom.scan")


def _binance_spot(symbols: list[str]) -> dict[str, float]:
    if not symbols:
        return {}
    resp = httpx.get(
        "https://data-api.binance.vision/api/v3/ticker/price",
        params={"symbols": json.dumps(symbols, separators=(",", ":"))},
        timeout=10.0,
    )
    resp.raise_for_status()
    return {row["symbol"]: float(row["price"]) for row in resp.json()}


def _price_context(conn: Any, settings: Settings) -> PriceContext:
    if not settings.quant_price_markets_enabled:
        return PriceContext()
    try:
        return build_price_context(
            now=datetime.now(UTC),
            symbols=["BTCUSDT", "ETHUSDT"],
            load_klines=lambda symbol, start, end: repos.load_kline_history(
                conn, instrument=symbol, interval="1h", start=start, end=end
            ),
            fetch_spot=_binance_spot,
        )
    except Exception:
        logger.warning("price context unavailable; threshold markets use the LLM", exc_info=True)
        return PriceContext()


def record_triage_usage(budget: Any, *, cost: float, skipped: bool) -> None:
    """Skipped triage never called a model, so it must not consume the daily call count."""
    if skipped:
        return
    budget.record(cost)


def prioritize_markets(markets: list[Any], now: datetime) -> list[Any]:
    """Put markets ending within seven days first, preserving volume order within groups."""

    def priority(market: Any) -> int:
        end = getattr(market, "end_time", None)
        if end is None:
            return 1
        if end.tzinfo is None:
            end = end.replace(tzinfo=UTC)
        hours = (end - now).total_seconds() / 3600
        return 0 if 0 < hours <= 168 else 1

    return sorted(markets, key=priority)


def run(
    *,
    adapter: Any | None = None,
    research: Any | None = None,
    notifier: Any | None = None,
    settings: Settings | None = None,
    price_context: PriceContext | None = None,
) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = settings or get_settings()
    owns_adapter = adapter is None
    owns_research = research is None
    owns_notifier = notifier is None
    adapter = adapter or PolymarketAdapter(settings)
    research = research or OpenCodeGoClient(settings)
    notifier = notifier or TelegramNotifier(settings)
    detail: dict = {
        "candidates": 0,
        "forecasts": 0,
        "quant_forecasts": 0,
        "notified": 0,
        "notify_errors": 0,
        "skipped_budget": 0,
        "skipped_recent": 0,
        "market_errors": 0,
        "listed": 0,
        "tradable_listed": 0,
        "reject_price_band": 0,
        "reject_price_missing": 0,
        "reject_liquidity": 0,
        "reject_volume": 0,
        "reject_spread": 0,
        "reject_hours": 0,
        "reject_category": 0,
        "skipped_unknown_outcome": 0,
        "blind_forecasts": 0,
        "news_ok": 0,
        "news_empty": 0,
        "news_error": 0,
    }

    try:
        with connection(settings) as conn:
            # LLM spend must survive market-level rollbacks.
            usage_conn = connect(settings, autocommit=True)
            try:
                job_id = repos.start_job_run(conn, "scan")
                conn.commit()
                try:
                    cfg = FilterConfig.from_settings(settings)
                    budget = BudgetBreaker(usage_conn, settings.llm_daily_budget_usd)
                    price_ctx = (
                        price_context
                        if price_context is not None
                        else _price_context(conn, settings)
                    )
                    conn.commit()
                    stop = pred_stop_decision(
                        _load_calibration_rows(
                            conn, PROMPT_VERSION, settings.pred_calibration_model or None
                        )
                    )
                    if stop["stopped"]:
                        detail["pred_stopped"] = True
                        detail["pred_stop_skill"] = stop["skill"]
                        repos.finish_job_run(conn, job_id, status="ok", detail=detail)
                        conn.commit()
                        logger.info("PRED stopped after 100 markets: %s", stop)
                        return 0

                    markets = adapter.list_tradable_markets()
                    if isinstance(adapter, PolymarketAdapter):
                        try:
                            soon = adapter.list_tradable_markets(max_hours=168)
                        except Exception:
                            logger.warning("short-term market listing failed", exc_info=True)
                            soon = []
                        merged = {m.market_id: m for m in soon}
                        for m in markets:
                            merged.setdefault(m.market_id, m)
                        markets = list(merged.values())
                    markets = prioritize_markets(markets, datetime.now(UTC))
                    detail["tradable_listed"] = len(markets)
                    detail["listed"] = len(markets)
                    estimates_done = 0
                    calibration_profile = None

                    for market in markets:
                        try:
                            with conn.transaction():
                                repos.upsert_market(conn, market)
                                # Use list payload; Gamma /markets/{conditionId} returns 422.
                                snap = adapter.snapshot(
                                    market.market_id, raw=market.raw or None
                                )
                                snap_id = repos.insert_snapshot(conn, snap)
                                book = adapter.orderbook(market.market_id)
                                candidate, reason = classify_polymarket_candidate(
                                    market, snap, book, cfg
                                )
                                if candidate is None:
                                    if reason in detail:
                                        detail[reason] += 1
                                    continue
                                cand_id = repos.insert_candidate(conn, candidate, snap_id)
                                detail["candidates"] += 1

                                quant = price_ctx.price_candidate(candidate)
                                if (
                                    quant is None
                                    and estimates_done >= settings.llm_max_estimates_per_run
                                ):
                                    continue
                                if quant is not None:
                                    recent = repos.has_recent_forecast(
                                        conn,
                                        candidate.venue,
                                        candidate.market_id,
                                        settings.forecast_cooldown_hours,
                                    )
                                else:
                                    recent = repos.has_recent_forecast(
                                        conn,
                                        candidate.venue,
                                        candidate.market_id,
                                        settings.forecast_cooldown_hours,
                                        prompt_versions=list(LLM_PROMPT_VERSIONS),
                                    )
                                if recent:
                                    detail["skipped_recent"] += 1
                                    continue

                                if quant is not None:
                                    result = quant
                                else:
                                    candidate = with_market_context(candidate, market)
                                    if not candidate.yes_outcome:
                                        detail["skipped_unknown_outcome"] += 1
                                        logger.info(
                                            "skip forecast for %s: cannot determine YES outcome",
                                            candidate.market_id,
                                        )
                                        continue
                                    if not budget.allow(0.05):
                                        detail["skipped_budget"] += 1
                                        continue

                                    worth, triage_cost = research.triage_worth_estimating(
                                        candidate
                                    )
                                    record_triage_usage(
                                        budget,
                                        cost=triage_cost,
                                        skipped=bool(research._skip_triage())
                                        if hasattr(research, "_skip_triage")
                                        else triage_cost == 0.0,
                                    )
                                    if not worth:
                                        continue

                                    if not budget.allow(0.05):
                                        detail["skipped_budget"] += 1
                                        continue

                                    variant = (
                                        variant_for_market(candidate.market_id)
                                        if settings.pred_ab_enabled
                                        else "informed"
                                    )
                                    result = research.estimate(candidate, variant=variant)
                                    budget.record(result.cost_usd)
                                    news_status = getattr(result, "news_status", None)
                                    if news_status in {"ok", "empty", "error"}:
                                        detail[f"news_{news_status}"] += 1
                                if (
                                    quant is None
                                    and result.estimate is not None
                                    and is_openrouter_base(settings.opencode_go_base)
                                    and result.model != settings.opencode_chat_model
                                ):
                                    detail["model_mismatch"] = detail.get("model_mismatch", 0) + 1
                                    logger.warning(
                                        "discard forecast from unexpected model %s", result.model
                                    )
                                    continue
                                if result.estimate is None:
                                    logger.warning(
                                        "estimate failed for %s: %s",
                                        candidate.market_id,
                                        result.error,
                                    )
                                    continue

                                forecast_id = repos.insert_forecast(
                                    conn,
                                    candidate_id=cand_id,
                                    venue=candidate.venue,
                                    market_id=candidate.market_id,
                                    estimate=result.estimate,
                                    market_price=candidate.yes_price,
                                    model=result.model,
                                    prompt_version=result.prompt_version,
                                    tokens_in=result.tokens_in,
                                    tokens_out=result.tokens_out,
                                    cost_usd=result.cost_usd,
                                    snapshot_id=snap_id,
                                    fee_rate=polymarket_fee_rate(market.raw),
                                    strategy=settings.strategy_polymarket,
                                    strategy_version=version_for(
                                        settings.strategy_polymarket,
                                        settings.strategy_version,
                                    ),
                                )
                                detail["forecasts"] += 1
                                if quant is not None:
                                    # Scored against the market like any forecast, but never
                                    # proposed or notified: it exists to measure the model.
                                    detail["quant_forecasts"] += 1
                                    continue
                                estimates_done += 1
                                if "-blind" in result.prompt_version:
                                    # Control arm is stored for research only.
                                    detail["blind_forecasts"] += 1
                                    continue
                                if result.prompt_version.endswith("-nonews"):
                                    # Stored separately; excluded from the informed arm.
                                    continue

                                open_exp = repos.get_open_exposure_usd(conn)
                                if calibration_profile is None:
                                    with conn.transaction():
                                        calibration_profile = build_calibration_profile(
                                            _load_calibration_rows(
                                                conn,
                                                PROMPT_VERSION,
                                                settings.pred_calibration_model or None,
                                            )
                                        )
                                weight = calibration_profile.weight_for(candidate.category)
                                view = View(
                                    instrument=f"{candidate.venue}:{candidate.market_id}",
                                    kind="probability",
                                    value=shrink_probability(
                                        result.estimate.p, candidate.yes_price, weight
                                    ),
                                    confidence=result.estimate.confidence,
                                    event_key=candidate.market_id,
                                    meta={
                                        "m": candidate.yes_price,
                                        "spread": candidate.spread,
                                        "polymarket_fee_rate": polymarket_fee_rate(market.raw),
                                        "liquidity": candidate.liquidity,
                                        "hours_to_end": candidate.hours_to_end,
                                        "market_id": candidate.market_id,
                                        "venue": candidate.venue,
                                    },
                                )
                                risk = size_probability(
                                    view,
                                    config=SizerConfig.from_settings(settings),
                                    open_exposure_usd=open_exp,
                                )
                                if weight <= 0.0:
                                    risk = replace(
                                        risk,
                                        allow=False,
                                        size_usd=0.0,
                                        qty=0.0,
                                        target=None,
                                        reason=f"calibration_{calibration_profile.overall.status}"
                                        if calibration_profile.overall.status != "calibrated"
                                        else "calibration_category_blocked",
                                    )
                                decision_id = repos.insert_decision(
                                    conn,
                                    forecast_id=forecast_id,
                                    venue=candidate.venue,
                                    market_id=candidate.market_id,
                                    action="proposed" if risk.allow else "blocked",
                                    suggested_size_usd=risk.size_usd,
                                    risk_allow=risk.allow,
                                    risk_reason=risk.reason,
                                    source="scan",
                                    strategy=settings.strategy_polymarket,
                                    strategy_version=version_for(
                                        settings.strategy_polymarket,
                                        settings.strategy_version,
                                    ),
                                )
                                if risk.allow:
                                    try:
                                        sent = notifier.send_candidate(
                                            decision_id=decision_id,
                                            question=candidate.question,
                                            p=result.estimate.p,
                                            m=candidate.yes_price,
                                            size_usd=risk.size_usd,
                                            risk_reason=risk.reason,
                                            rationale=result.estimate.rationale,
                                        )
                                        if sent:
                                            detail["notified"] += 1
                                    except Exception:
                                        detail["notify_errors"] += 1
                                        logger.exception(
                                            "notify failed for decision %s", decision_id
                                        )
                            conn.commit()
                        except Exception:
                            detail["market_errors"] += 1
                            logger.exception("skip market %s", market.market_id)
                            conn.rollback()
                            continue

                    pruned = repos.prune_snapshots(conn, settings.snapshot_retention_days)
                    detail["pruned_snapshots"] = pruned
                    repos.finish_job_run(conn, job_id, status="ok", detail=detail)
                    conn.commit()
                    logger.info("scan done: %s", detail)
                    return 0
                except Exception as exc:
                    logger.exception("scan failed")
                    try:
                        conn.rollback()
                        repos.finish_job_run(
                            conn, job_id, status="error", detail=detail, error=str(exc)
                        )
                        conn.commit()
                    except Exception:
                        logger.exception("failed to record scan job error after rollback")
                    return 1
            finally:
                usage_conn.close()
    finally:
        if owns_adapter:
            adapter.close()
        if owns_research:
            research.close()
        if owns_notifier:
            notifier.close()


def main() -> None:
    import argparse

    from fathom.jobs.periodic import run_periodic

    parser = argparse.ArgumentParser(prog="fathom-scan")
    parser.add_argument(
        "--if-due",
        action="store_true",
        help="Skip if a scan succeeded within the last two hours",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    sys.exit(run_periodic("scan", run, force=not args.if_due))


if __name__ == "__main__":
    main()
