from __future__ import annotations

import json
from datetime import UTC, date, datetime
from typing import Any

import psycopg

from fathom.core.models import Candidate, ForecastEstimate, Market, MarketSnapshot


def upsert_market(conn: psycopg.Connection, market: Market) -> None:
    conn.execute(
        """
        INSERT INTO markets (venue, market_id, slug, question, category, end_time, raw, updated_at)
        VALUES (%(venue)s, %(market_id)s, %(slug)s, %(question)s, %(category)s, %(end_time)s,
                %(raw)s::jsonb, NOW())
        ON CONFLICT (venue, market_id) DO UPDATE SET
          slug = EXCLUDED.slug,
          question = EXCLUDED.question,
          category = EXCLUDED.category,
          end_time = EXCLUDED.end_time,
          raw = EXCLUDED.raw,
          updated_at = NOW()
        """,
        {
            "venue": market.venue,
            "market_id": market.market_id,
            "slug": market.slug,
            "question": market.question,
            "category": market.category,
            "end_time": market.end_time,
            "raw": json.dumps(market.raw),
        },
    )


def insert_snapshot(conn: psycopg.Connection, snap: MarketSnapshot) -> int:
    row = conn.execute(
        """
        INSERT INTO market_snapshots
          (venue, market_id, yes_price, no_price, mid_price, volume_24h, liquidity, spread,
           captured_at, raw)
        VALUES
          (%(venue)s, %(market_id)s, %(yes_price)s, %(no_price)s, %(mid_price)s, %(volume_24h)s,
           %(liquidity)s, %(spread)s, %(captured_at)s, %(raw)s::jsonb)
        RETURNING id
        """,
        {
            "venue": snap.venue,
            "market_id": snap.market_id,
            "yes_price": snap.yes_price,
            "no_price": snap.no_price,
            "mid_price": snap.mid_price,
            "volume_24h": snap.volume_24h,
            "liquidity": snap.liquidity,
            "spread": snap.spread,
            "captured_at": snap.captured_at,
            "raw": json.dumps(snap.raw),
        },
    ).fetchone()
    assert row is not None
    return int(row["id"])


def insert_candidate(
    conn: psycopg.Connection, candidate: Candidate, snapshot_id: int | None
) -> int:
    row = conn.execute(
        """
        INSERT INTO candidates
          (venue, market_id, question, yes_price, liquidity, volume_24h, spread, hours_to_end,
           category, passed_rules, snapshot_id, strategy, strategy_version)
        VALUES
          (%(venue)s, %(market_id)s, %(question)s, %(yes_price)s, %(liquidity)s, %(volume_24h)s,
           %(spread)s, %(hours_to_end)s, %(category)s, %(passed_rules)s::jsonb, %(snapshot_id)s,
           %(strategy)s, %(strategy_version)s)
        RETURNING id
        """,
        {
            "venue": candidate.venue,
            "market_id": candidate.market_id,
            "question": candidate.question,
            "yes_price": candidate.yes_price,
            "liquidity": candidate.liquidity,
            "volume_24h": candidate.volume_24h,
            "spread": candidate.spread,
            "hours_to_end": candidate.hours_to_end,
            "category": candidate.category,
            "passed_rules": json.dumps(candidate.passed_rules),
            "snapshot_id": snapshot_id,
            "strategy": candidate.strategy,
            "strategy_version": candidate.strategy_version,
        },
    ).fetchone()
    assert row is not None
    return int(row["id"])


def insert_forecast(
    conn: psycopg.Connection,
    *,
    candidate_id: int,
    venue: str,
    market_id: str,
    estimate: ForecastEstimate,
    market_price: float,
    model: str,
    prompt_version: str,
    tokens_in: int,
    tokens_out: int,
    cost_usd: float,
    snapshot_id: int | None,
    strategy: str,
    strategy_version: str,
) -> int:
    row = conn.execute(
        """
        INSERT INTO forecasts
          (candidate_id, venue, market_id, p, m, rationale, counterargument, confidence,
           model, prompt_version, tokens_in, tokens_out, cost_usd, snapshot_id,
           strategy, strategy_version)
        VALUES
          (%(candidate_id)s, %(venue)s, %(market_id)s, %(p)s, %(m)s, %(rationale)s,
           %(counterargument)s, %(confidence)s, %(model)s, %(prompt_version)s, %(tokens_in)s,
           %(tokens_out)s, %(cost_usd)s, %(snapshot_id)s, %(strategy)s, %(strategy_version)s)
        RETURNING id
        """,
        {
            "candidate_id": candidate_id,
            "venue": venue,
            "market_id": market_id,
            "p": estimate.p,
            "m": market_price,
            "rationale": estimate.rationale,
            "counterargument": estimate.counterargument,
            "confidence": estimate.confidence,
            "model": model,
            "prompt_version": prompt_version,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "cost_usd": cost_usd,
            "snapshot_id": snapshot_id,
            "strategy": strategy,
            "strategy_version": strategy_version,
        },
    ).fetchone()
    assert row is not None
    return int(row["id"])


def insert_decision(
    conn: psycopg.Connection,
    *,
    forecast_id: int | None,
    venue: str,
    market_id: str,
    action: str,
    suggested_size_usd: float,
    risk_allow: bool,
    risk_reason: str,
    source: str,
    strategy: str,
    strategy_version: str,
) -> int:
    row = conn.execute(
        """
        INSERT INTO decisions
          (forecast_id, venue, market_id, action, suggested_size_usd, risk_allow, risk_reason,
           source, strategy, strategy_version)
        VALUES
          (%(forecast_id)s, %(venue)s, %(market_id)s, %(action)s, %(suggested_size_usd)s,
           %(risk_allow)s, %(risk_reason)s, %(source)s, %(strategy)s, %(strategy_version)s)
        RETURNING id
        """,
        {
            "forecast_id": forecast_id,
            "venue": venue,
            "market_id": market_id,
            "action": action,
            "suggested_size_usd": suggested_size_usd,
            "risk_allow": risk_allow,
            "risk_reason": risk_reason,
            "source": source,
            "strategy": strategy,
            "strategy_version": strategy_version,
        },
    ).fetchone()
    assert row is not None
    return int(row["id"])


def get_open_exposure_usd(conn: psycopg.Connection, venue: str | None = None) -> float:
    if venue:
        row = conn.execute(
            """
            SELECT COALESCE(SUM(notional_usd), 0) AS total
            FROM trades
            WHERE settled = FALSE AND (%(venue)s IS NULL OR venue = %(venue)s)
            """,
            {"venue": venue},
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT COALESCE(SUM(notional_usd), 0) AS total FROM trades WHERE settled = FALSE"
        ).fetchone()
    assert row is not None
    return float(row["total"])


def add_llm_usage(conn: psycopg.Connection, day: date, cost_usd: float, calls: int = 1) -> None:
    conn.execute(
        """
        INSERT INTO llm_usage (usage_date, cost_usd, calls)
        VALUES (%(day)s, %(cost)s, %(calls)s)
        ON CONFLICT (usage_date) DO UPDATE SET
          cost_usd = llm_usage.cost_usd + EXCLUDED.cost_usd,
          calls = llm_usage.calls + EXCLUDED.calls,
          updated_at = NOW()
        """,
        {"day": day, "cost": cost_usd, "calls": calls},
    )


def get_llm_spend_today(conn: psycopg.Connection, day: date | None = None) -> float:
    d = day or datetime.now(UTC).date()
    row = conn.execute(
        "SELECT COALESCE(cost_usd, 0) AS cost_usd FROM llm_usage WHERE usage_date = %s",
        (d,),
    ).fetchone()
    return float(row["cost_usd"]) if row else 0.0


def start_job_run(conn: psycopg.Connection, job_name: str) -> int:
    row = conn.execute(
        """
        INSERT INTO job_runs (job_name, status, started_at)
        VALUES (%s, 'running', NOW())
        RETURNING id
        """,
        (job_name,),
    ).fetchone()
    assert row is not None
    return int(row["id"])


def finish_job_run(
    conn: psycopg.Connection,
    job_id: int,
    *,
    status: str,
    detail: dict[str, Any] | None = None,
    error: str | None = None,
) -> None:
    conn.execute(
        """
        UPDATE job_runs
        SET status = %(status)s,
            finished_at = NOW(),
            detail = %(detail)s::jsonb,
            error = %(error)s
        WHERE id = %(id)s
        """,
        {
            "id": job_id,
            "status": status,
            "detail": json.dumps(detail or {}),
            "error": error,
        },
    )


def prune_snapshots(conn: psycopg.Connection, retention_days: int) -> int:
    row = conn.execute(
        """
        WITH deleted AS (
          DELETE FROM market_snapshots
          WHERE captured_at < NOW() - (%s || ' days')::interval
          RETURNING 1
        )
        SELECT COUNT(*) AS n FROM deleted
        """,
        (str(retention_days),),
    ).fetchone()
    assert row is not None
    return int(row["n"])


def list_unsettled_forecasts(conn: psycopg.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT f.*
        FROM forecasts f
        LEFT JOIN outcomes o ON o.forecast_id = f.id
        WHERE o.id IS NULL
        ORDER BY f.created_at ASC
        """
    ).fetchall()
    return list(rows)


def insert_outcome(
    conn: psycopg.Connection,
    *,
    forecast_id: int,
    venue: str,
    market_id: str,
    outcome: str,
    pnl_usd: float | None,
    brier_ai: float,
    brier_market: float,
    strategy: str,
    strategy_version: str,
) -> int:
    row = conn.execute(
        """
        INSERT INTO outcomes
          (forecast_id, venue, market_id, outcome, pnl_usd, brier_ai, brier_market,
           strategy, strategy_version)
        VALUES
          (%(forecast_id)s, %(venue)s, %(market_id)s, %(outcome)s, %(pnl_usd)s,
           %(brier_ai)s, %(brier_market)s, %(strategy)s, %(strategy_version)s)
        RETURNING id
        """,
        {
            "forecast_id": forecast_id,
            "venue": venue,
            "market_id": market_id,
            "outcome": outcome,
            "pnl_usd": pnl_usd,
            "brier_ai": brier_ai,
            "brier_market": brier_market,
            "strategy": strategy,
            "strategy_version": strategy_version,
        },
    ).fetchone()
    assert row is not None
    return int(row["id"])


def upsert_paper_position(
    conn: psycopg.Connection,
    *,
    symbol: str,
    side: str,
    qty: float,
    avg_price: float,
    strategy: str,
    strategy_version: str,
) -> None:
    conn.execute(
        """
        INSERT INTO paper_positions
          (symbol, side, qty, avg_price, strategy, strategy_version, updated_at)
        VALUES
          (%(symbol)s, %(side)s, %(qty)s, %(avg_price)s, %(strategy)s, %(strategy_version)s, NOW())
        ON CONFLICT (symbol, strategy) DO UPDATE SET
          side = EXCLUDED.side,
          qty = EXCLUDED.qty,
          avg_price = EXCLUDED.avg_price,
          strategy_version = EXCLUDED.strategy_version,
          updated_at = NOW()
        """,
        {
            "symbol": symbol,
            "side": side,
            "qty": qty,
            "avg_price": avg_price,
            "strategy": strategy,
            "strategy_version": strategy_version,
        },
    )


def get_paper_position(
    conn: psycopg.Connection, symbol: str, strategy: str
) -> dict[str, Any] | None:
    return conn.execute(
        "SELECT * FROM paper_positions WHERE symbol = %s AND strategy = %s",
        (symbol, strategy),
    ).fetchone()


def insert_paper_fill(
    conn: psycopg.Connection,
    *,
    symbol: str,
    side: str,
    qty: float,
    price: float,
    fee_usd: float,
    slippage_usd: float,
    strategy: str,
    strategy_version: str,
) -> int:
    row = conn.execute(
        """
        INSERT INTO paper_fills
          (symbol, side, qty, price, fee_usd, slippage_usd, strategy, strategy_version)
        VALUES
          (%(symbol)s, %(side)s, %(qty)s, %(price)s, %(fee_usd)s, %(slippage_usd)s,
           %(strategy)s, %(strategy_version)s)
        RETURNING id
        """,
        {
            "symbol": symbol,
            "side": side,
            "qty": qty,
            "price": price,
            "fee_usd": fee_usd,
            "slippage_usd": slippage_usd,
            "strategy": strategy,
            "strategy_version": strategy_version,
        },
    ).fetchone()
    assert row is not None
    return int(row["id"])


def update_decision_action(conn: psycopg.Connection, decision_id: int, action: str) -> None:
    conn.execute(
        "UPDATE decisions SET action = %s, updated_at = NOW() WHERE id = %s",
        (action, decision_id),
    )
