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
    fee_rate: float | None = None,
) -> int:
    row = conn.execute(
        """
        INSERT INTO forecasts
          (candidate_id, venue, market_id, p, m, rationale, counterargument, confidence,
           model, prompt_version, tokens_in, tokens_out, cost_usd, snapshot_id,
           strategy, strategy_version, fee_rate)
        VALUES
          (%(candidate_id)s, %(venue)s, %(market_id)s, %(p)s, %(m)s, %(rationale)s,
           %(counterargument)s, %(confidence)s, %(model)s, %(prompt_version)s, %(tokens_in)s,
           %(tokens_out)s, %(cost_usd)s, %(snapshot_id)s, %(strategy)s, %(strategy_version)s,
           %(fee_rate)s)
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
            "fee_rate": fee_rate,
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
    """Open prediction-market cost: execution positions plus unsettled manual trades."""
    row = conn.execute(
        """
        SELECT
          COALESCE((
            SELECT SUM(qty * avg_price)
            FROM exec_positions
            WHERE lane = 'PRED' AND mode = 'paper' AND qty > 0
          ), 0)
          +
          COALESCE((
            SELECT SUM(notional_usd)
            FROM trades
            WHERE settled = FALSE
              AND (%(venue)s::text IS NULL OR venue = %(venue)s)
          ), 0) AS total
        """,
        {"venue": venue},
    ).fetchone()
    assert row is not None
    return float(row["total"])


def forecast_age_hours(conn: psycopg.Connection, forecast_id: int) -> float | None:
    row = conn.execute(
        """
        SELECT EXTRACT(EPOCH FROM (NOW() - created_at)) / 3600.0 AS age
        FROM forecasts WHERE id = %s
        """,
        (forecast_id,),
    ).fetchone()
    return float(row["age"]) if row else None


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
            finished_at = clock_timestamp(),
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
    """Delete old market_snapshots that nothing references.

    quote_history and kline_history are not touched.
    """
    row = conn.execute(
        """
        WITH deleted AS (
          DELETE FROM market_snapshots s
          WHERE s.captured_at < NOW() - (%s || ' days')::interval
            AND NOT EXISTS (SELECT 1 FROM candidates c WHERE c.snapshot_id = s.id)
            AND NOT EXISTS (SELECT 1 FROM forecasts f WHERE f.snapshot_id = s.id)
          RETURNING 1
        )
        SELECT COUNT(*) AS n FROM deleted
        """,
        (str(retention_days),),
    ).fetchone()
    assert row is not None
    return int(row["n"])


def has_recent_forecast(
    conn: psycopg.Connection,
    venue: str,
    market_id: str,
    hours: float,
    prompt_versions: list[str] | None = None,
) -> bool:
    if prompt_versions is not None:
        row = conn.execute(
            """
            SELECT 1 FROM forecasts
            WHERE venue = %s AND market_id = %s
              AND created_at > NOW() - make_interval(secs => %s)
              AND prompt_version = ANY(%s)
            LIMIT 1
            """,
            (venue, market_id, hours * 3600.0, prompt_versions),
        ).fetchone()
        return row is not None
    row = conn.execute(
        """
        SELECT 1 FROM forecasts
        WHERE venue = %s AND market_id = %s
          AND created_at > NOW() - make_interval(secs => %s)
        LIMIT 1
        """,
        (venue, market_id, hours * 3600.0),
    ).fetchone()
    return row is not None


def list_unsettled_trade_markets(conn: psycopg.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT DISTINCT venue, market_id
        FROM trades
        WHERE settled = FALSE
        ORDER BY venue, market_id
        """
    ).fetchall()
    return list(rows)


def settle_trades(conn: psycopg.Connection, *, venue: str, market_id: str, outcome: str) -> int:
    from fathom.settle.metrics import trade_pnl

    rows = conn.execute(
        """
        SELECT id, side, price, qty, fee_usd
        FROM trades
        WHERE venue = %s AND market_id = %s AND settled = FALSE
        """,
        (venue, market_id),
    ).fetchall()
    n = 0
    for row in rows:
        pnl = trade_pnl(
            str(row["side"]),
            float(row["price"]),
            float(row["qty"]),
            float(row["fee_usd"] or 0),
            outcome,
        )
        conn.execute(
            """
            UPDATE trades
            SET settled = TRUE, pnl_usd = %s, settled_at = NOW()
            WHERE id = %s
            """,
            (pnl, row["id"]),
        )
        n += 1
    return n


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


# --- exec ledger ---


def get_exec_controls(conn: psycopg.Connection, strategy: str) -> dict[str, Any] | None:
    return conn.execute("SELECT * FROM exec_controls WHERE strategy = %s", (strategy,)).fetchone()


def list_exec_controls(conn: psycopg.Connection) -> list[dict[str, Any]]:
    return list(conn.execute("SELECT * FROM exec_controls ORDER BY strategy").fetchall())


def upsert_exec_controls(
    conn: psycopg.Connection,
    *,
    strategy: str,
    lane: str,
    mode: str = "paper",
    halted: bool = False,
    halt_reason: str = "",
    daily_loss_limit_usd: float = 5.0,
    max_order_usd: float = 10.0,
    max_open_positions: int = 3,
    bankroll_usd: float = 100.0,
    symbol_whitelist: str = "BTCUSDT,ETHUSDT",
    cooldown_seconds: int = 300,
) -> None:
    conn.execute(
        """
        INSERT INTO exec_controls (
          strategy, lane, mode, halted, halt_reason, daily_loss_limit_usd, max_order_usd,
          max_open_positions, bankroll_usd, symbol_whitelist, cooldown_seconds, updated_at
        ) VALUES (
          %(strategy)s, %(lane)s, %(mode)s, %(halted)s, %(halt_reason)s, %(daily_loss_limit_usd)s,
          %(max_order_usd)s, %(max_open_positions)s, %(bankroll_usd)s, %(symbol_whitelist)s,
          %(cooldown_seconds)s, NOW()
        )
        ON CONFLICT (strategy) DO UPDATE SET
          lane = EXCLUDED.lane,
          mode = EXCLUDED.mode,
          halted = EXCLUDED.halted,
          halt_reason = EXCLUDED.halt_reason,
          daily_loss_limit_usd = EXCLUDED.daily_loss_limit_usd,
          max_order_usd = EXCLUDED.max_order_usd,
          max_open_positions = EXCLUDED.max_open_positions,
          bankroll_usd = EXCLUDED.bankroll_usd,
          symbol_whitelist = EXCLUDED.symbol_whitelist,
          cooldown_seconds = EXCLUDED.cooldown_seconds,
          updated_at = NOW()
        """,
        {
            "strategy": strategy,
            "lane": lane,
            "mode": mode,
            "halted": halted,
            "halt_reason": halt_reason,
            "daily_loss_limit_usd": daily_loss_limit_usd,
            "max_order_usd": max_order_usd,
            "max_open_positions": max_open_positions,
            "bankroll_usd": bankroll_usd,
            "symbol_whitelist": symbol_whitelist,
            "cooldown_seconds": cooldown_seconds,
        },
    )


def set_exec_mode(conn: psycopg.Connection, strategy: str, mode: str) -> None:
    conn.execute(
        "UPDATE exec_controls SET mode = %s, updated_at = NOW() WHERE strategy = %s",
        (mode, strategy),
    )


def halt_exec_strategy(conn: psycopg.Connection, strategy: str, *, reason: str) -> None:
    conn.execute(
        """
        UPDATE exec_controls
        SET halted = TRUE, halt_reason = %s, updated_at = NOW()
        WHERE strategy = %s
          AND NOT (
            halted
            AND halt_reason NOT IN ('daily_loss_limit', 'drawdown')
            AND %s IN ('daily_loss_limit', 'drawdown')
          )
        """,
        (reason, strategy, reason),
    )


def halt_all_exec(conn: psycopg.Connection, *, reason: str = "kill") -> int:
    row = conn.execute(
        """
        WITH u AS (
          UPDATE exec_controls
          SET halted = TRUE, halt_reason = %s, updated_at = NOW()
          RETURNING 1
        )
        SELECT COUNT(*) AS n FROM u
        """,
        (reason,),
    ).fetchone()
    assert row is not None
    return int(row["n"])


def resume_exec_strategy(conn: psycopg.Connection, strategy: str) -> None:
    conn.execute(
        """
        UPDATE exec_controls
        SET halted = FALSE, halt_reason = '', updated_at = NOW()
        WHERE strategy = %s
        """,
        (strategy,),
    )


def get_exec_position(
    conn: psycopg.Connection, strategy: str, symbol_or_market: str, mode: str
) -> dict[str, Any] | None:
    return conn.execute(
        """
        SELECT * FROM exec_positions
        WHERE strategy = %s AND symbol_or_market = %s AND mode = %s
        """,
        (strategy, symbol_or_market, mode),
    ).fetchone()


def list_exec_positions(
    conn: psycopg.Connection, *, strategy: str | None = None, mode: str | None = None
) -> list[dict[str, Any]]:
    q = "SELECT * FROM exec_positions WHERE TRUE"
    params: list[Any] = []
    if strategy:
        q += " AND strategy = %s"
        params.append(strategy)
    if mode:
        q += " AND mode = %s"
        params.append(mode)
    q += " ORDER BY updated_at DESC"
    return list(conn.execute(q, params).fetchall())


def upsert_exec_position(
    conn: psycopg.Connection,
    *,
    strategy: str,
    lane: str,
    symbol_or_market: str,
    mode: str,
    side: str,
    qty: float,
    avg_price: float,
    realized_pnl_usd: float | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO exec_positions (
          strategy, lane, symbol_or_market, mode, side, qty, avg_price, realized_pnl_usd, updated_at
        ) VALUES (
          %(strategy)s, %(lane)s, %(symbol_or_market)s, %(mode)s, %(side)s, %(qty)s,
          %(avg_price)s, COALESCE(%(realized_pnl_usd)s, 0), NOW()
        )
        ON CONFLICT (strategy, symbol_or_market, mode) DO UPDATE SET
          side = EXCLUDED.side,
          qty = EXCLUDED.qty,
          avg_price = EXCLUDED.avg_price,
          realized_pnl_usd = CASE
            WHEN %(realized_pnl_usd)s IS NULL THEN exec_positions.realized_pnl_usd
            ELSE EXCLUDED.realized_pnl_usd
          END,
          lane = EXCLUDED.lane,
          updated_at = NOW()
        """,
        {
            "strategy": strategy,
            "lane": lane,
            "symbol_or_market": symbol_or_market,
            "mode": mode,
            "side": side,
            "qty": qty,
            "avg_price": avg_price,
            "realized_pnl_usd": realized_pnl_usd,
        },
    )


def set_trend_components(
    conn: psycopg.Connection,
    strategy: str,
    symbol: str,
    mode: str,
    components: dict[str, float],
) -> None:
    conn.execute(
        """
        UPDATE exec_positions SET trend_components = %s::jsonb
        WHERE strategy = %s AND symbol_or_market = %s AND mode = %s
        """,
        (json.dumps(components), strategy, symbol, mode),
    )


def find_exec_order_by_client_id(
    conn: psycopg.Connection, client_order_id: str
) -> dict[str, Any] | None:
    return conn.execute(
        "SELECT * FROM exec_orders WHERE client_order_id = %s",
        (client_order_id,),
    ).fetchone()


def unresolved_live_orders(conn: psycopg.Connection, strategy: str) -> list[dict[str, Any]]:
    return list(
        conn.execute(
            """
            SELECT * FROM exec_orders
            WHERE strategy = %s AND mode = 'live'
              AND status IN ('pending', 'submitted', 'unknown')
            ORDER BY id
            """,
            (strategy,),
        ).fetchall()
    )


def latest_exec_order_for_signal(
    conn: psycopg.Connection, strategy: str, signal_key: str, mode: str
) -> dict[str, Any] | None:
    return conn.execute(
        """
        SELECT * FROM exec_orders
        WHERE strategy = %s AND mode = %s AND signal_json ->> 'signal_key' = %s
        ORDER BY id DESC LIMIT 1
        """,
        (strategy, mode, signal_key),
    ).fetchone()


def latest_exec_order_for_symbol(
    conn: psycopg.Connection, strategy: str, symbol: str, mode: str
) -> dict[str, Any] | None:
    return conn.execute(
        """
        SELECT id, side, status, reject_reason
        FROM exec_orders
        WHERE strategy = %s AND symbol_or_market = %s AND mode = %s
        ORDER BY id DESC
        LIMIT 1
        """,
        (strategy, symbol, mode),
    ).fetchone()


def insert_exec_order(
    conn: psycopg.Connection,
    *,
    client_order_id: str,
    strategy: str,
    lane: str,
    venue: str,
    symbol_or_market: str,
    side: str,
    qty: float,
    limit_price: float | None,
    notional_usd: float,
    mode: str,
    status: str,
    reject_reason: str = "",
    signal_json: dict[str, Any] | None = None,
    venue_order_id: str | None = None,
    strategy_version: str | None = None,
) -> int:
    columns = _exec_order_columns(conn)
    fields = [
        "client_order_id",
        "strategy",
        "lane",
        "venue",
        "symbol_or_market",
        "side",
        "qty",
        "limit_price",
        "notional_usd",
        "mode",
        "status",
        "reject_reason",
        "signal_json",
        "venue_order_id",
    ]
    if strategy_version is not None and "strategy_version" in columns:
        fields.append("strategy_version")
    reset = bool((signal_json or {}).get("paper_reset"))
    if reset:
        fields.append("data_flag")
    payload = {
        "client_order_id": client_order_id,
        "strategy": strategy,
        "lane": lane,
        "venue": venue,
        "symbol_or_market": symbol_or_market,
        "side": side,
        "qty": qty,
        "limit_price": limit_price,
        "notional_usd": notional_usd,
        "mode": mode,
        "status": status,
        "reject_reason": reject_reason,
        "signal_json": json.dumps(signal_json or {}),
        "venue_order_id": venue_order_id,
        "strategy_version": strategy_version or "",
        "data_flag": "legacy_reset",
    }
    col_sql = ", ".join(fields)
    val_sql = ", ".join(
        f"%({name})s::jsonb" if name == "signal_json" else f"%({name})s" for name in fields
    )
    row = conn.execute(
        f"INSERT INTO exec_orders ({col_sql}) VALUES ({val_sql}) RETURNING id",
        payload,
    ).fetchone()
    assert row is not None
    return int(row["id"])


def _exec_order_columns(conn: psycopg.Connection) -> set[str]:
    cache = getattr(conn, "_fathom_exec_order_columns", None)
    if isinstance(cache, set):
        return cache
    rows = conn.execute(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'exec_orders'
        """
    ).fetchall()
    found = {str(row["column_name"]) for row in rows}
    try:
        conn._fathom_exec_order_columns = found  # type: ignore[attr-defined]
    except Exception:
        pass
    return found


def update_exec_order_status(
    conn: psycopg.Connection,
    order_id: int,
    *,
    status: str,
    reject_reason: str = "",
    venue_order_id: str | None = None,
    filled_qty: float | None = None,
    fill_model: str | None = None,
    quote_snapshot: dict[str, Any] | None = None,
    venue_detail: dict[str, Any] | None = None,
) -> None:
    columns = _exec_order_columns(conn)
    db_status = status
    if status == "partial" and "filled_qty" not in columns:
        db_status = "submitted"
    sets = [
        "status = %(status)s",
        "reject_reason = %(reject_reason)s",
        "venue_order_id = COALESCE(%(venue_order_id)s, venue_order_id)",
        "updated_at = NOW()",
    ]
    params: dict[str, Any] = {
        "id": order_id,
        "status": db_status,
        "reject_reason": reject_reason,
        "venue_order_id": venue_order_id,
    }
    if filled_qty is not None and "filled_qty" in columns:
        sets.append("filled_qty = %(filled_qty)s")
        params["filled_qty"] = filled_qty
    if fill_model and "fill_model" in columns:
        sets.append("fill_model = %(fill_model)s")
        params["fill_model"] = fill_model
    if quote_snapshot is not None and "quote_snapshot" in columns:
        sets.append("quote_snapshot = %(quote_snapshot)s::jsonb")
        params["quote_snapshot"] = json.dumps(quote_snapshot)
    if venue_detail is not None and "venue_detail" in columns:
        sets.append("venue_detail = %(venue_detail)s::jsonb")
        params["venue_detail"] = json.dumps(venue_detail)
    if db_status in ("submitted", "partial", "filled") and "submitted_at" in columns:
        sets.append("submitted_at = COALESCE(submitted_at, NOW())")
    conn.execute(
        f"UPDATE exec_orders SET {', '.join(sets)} WHERE id = %(id)s",
        params,
    )


def list_fills_for_derive(conn: psycopg.Connection) -> list[dict[str, Any]]:
    manual_sql = """
        SELECT
          COALESCE(f.strategy, o.strategy) AS strategy,
          COALESCE(f.lane, o.lane) AS lane,
          COALESCE(f.symbol_or_market, o.symbol_or_market) AS symbol,
          f.mode,
          COALESCE(f.side, o.side) AS side,
          f.qty, f.price, f.fee_usd
        FROM exec_fills f
        LEFT JOIN exec_orders o ON o.id = f.order_id
        ORDER BY f.id
    """
    order_sql = """
        SELECT o.strategy, o.lane, o.symbol_or_market AS symbol, f.mode, o.side,
               f.qty, f.price, f.fee_usd
        FROM exec_fills f
        JOIN exec_orders o ON o.id = f.order_id
        ORDER BY f.id
    """
    try:
        return list(conn.execute(manual_sql).fetchall())
    except Exception:
        conn.rollback()
        return list(conn.execute(order_sql).fetchall())


def insert_equity_snapshot(
    conn: psycopg.Connection,
    *,
    strategy: str,
    mode: str,
    cash: float,
    mtm_value: float,
    realized: float,
    unrealized: float,
) -> int:
    row = conn.execute(
        """
        INSERT INTO equity_snapshots (strategy, mode, cash, mtm_value, realized, unrealized)
        VALUES (%(strategy)s, %(mode)s, %(cash)s, %(mtm)s, %(realized)s, %(unrealized)s)
        RETURNING id
        """,
        {
            "strategy": strategy,
            "mode": mode,
            "cash": cash,
            "mtm": mtm_value,
            "realized": realized,
            "unrealized": unrealized,
        },
    ).fetchone()
    assert row is not None
    return int(row["id"])


def import_manual_trades(conn: psycopg.Connection) -> int:
    """Copy unsettled board trades into exec_fills. No-op until the ledger migration exists."""
    try:
        rows = conn.execute(
            """
            SELECT t.*
            FROM trades t
            WHERE NOT EXISTS (
              SELECT 1 FROM exec_fills f
              WHERE f.venue_fill_id = 'trade:' || t.id::text
            )
            ORDER BY t.id
            """
        ).fetchall()
    except Exception:
        conn.rollback()
        return 0
    inserted = 0
    for trade in rows:
        raw_side = str(trade["side"]).lower()
        side = "buy" if raw_side in ("buy", "yes", "long") else "sell"
        try:
            conn.execute(
                """
                INSERT INTO exec_fills (
                  order_id, price, qty, fee_usd, slippage_usd, mode, venue_fill_id,
                  realized_pnl_usd, source, strategy, lane, symbol_or_market, side
                ) VALUES (
                  NULL, %(price)s, %(qty)s, %(fee)s, 0, 'paper', %(fill_id)s,
                  %(realized)s, 'manual', %(strategy)s, 'PRED', %(symbol)s, %(side)s
                )
                """,
                {
                    "price": trade["price"],
                    "qty": trade["qty"],
                    "fee": trade["fee_usd"],
                    "fill_id": f"trade:{trade['id']}",
                    "realized": -float(trade["fee_usd"] or 0) if side == "buy" else None,
                    "strategy": trade["strategy"],
                    "symbol": trade["market_id"],
                    "side": side,
                },
            )
            inserted += 1
        except Exception:
            conn.rollback()
            return inserted
    return inserted


def insert_exec_fill(
    conn: psycopg.Connection,
    *,
    order_id: int,
    price: float,
    qty: float,
    fee_usd: float,
    slippage_usd: float,
    mode: str,
    venue_fill_id: str | None = None,
    realized_pnl_usd: float | None = None,
) -> int:
    row = conn.execute(
        """
        INSERT INTO exec_fills
          (order_id, price, qty, fee_usd, slippage_usd, mode, venue_fill_id, realized_pnl_usd)
        VALUES
          (%(order_id)s, %(price)s, %(qty)s, %(fee_usd)s, %(slippage_usd)s, %(mode)s,
           %(venue_fill_id)s, %(realized_pnl_usd)s)
        RETURNING id
        """,
        {
            "order_id": order_id,
            "price": price,
            "qty": qty,
            "fee_usd": fee_usd,
            "slippage_usd": slippage_usd,
            "mode": mode,
            "venue_fill_id": venue_fill_id,
            "realized_pnl_usd": realized_pnl_usd,
        },
    ).fetchone()
    assert row is not None
    return int(row["id"])


def today_exec_pnl(conn: psycopg.Connection, strategy: str, mode: str) -> float:
    extended_sql = """
        SELECT COALESCE(SUM(COALESCE(f.realized_pnl_usd, 0)), 0) AS pnl
        FROM exec_fills f
        LEFT JOIN exec_orders o ON o.id = f.order_id
        WHERE COALESCE(f.strategy, o.strategy) = %s AND f.mode = %s
          AND f.created_at >= date_trunc('day', NOW() AT TIME ZONE 'UTC')
                            AT TIME ZONE 'UTC'
    """
    legacy_sql = """
        SELECT COALESCE(SUM(COALESCE(f.realized_pnl_usd, 0)), 0) AS pnl
        FROM exec_fills f
        JOIN exec_orders o ON o.id = f.order_id
        WHERE o.strategy = %s AND o.mode = %s
          AND f.created_at >= date_trunc('day', NOW() AT TIME ZONE 'UTC')
                            AT TIME ZONE 'UTC'
    """
    try:
        conn.execute("SAVEPOINT fathom_today_pnl")
        row = conn.execute(extended_sql, (strategy, mode)).fetchone()
        conn.execute("RELEASE SAVEPOINT fathom_today_pnl")
    except Exception:
        try:
            conn.execute("ROLLBACK TO SAVEPOINT fathom_today_pnl")
        except Exception:
            conn.rollback()
        row = conn.execute(legacy_sql, (strategy, mode)).fetchone()
    assert row is not None
    return float(row["pnl"])


def today_equity_change(
    conn: psycopg.Connection,
    strategy: str,
    mode: str,
    *,
    current_equity: float | None = None,
) -> float | None:
    """Return today's equity change vs first snapshot of the UTC day, or None if unavailable."""
    try:
        conn.execute("SAVEPOINT fathom_today_eq")
        first_row = conn.execute(
            """
            SELECT cash + mtm_value AS equity
            FROM equity_snapshots
            WHERE strategy = %s AND mode = %s
              AND ts >= date_trunc('day', NOW() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
            ORDER BY ts ASC
            LIMIT 1
            """,
            (strategy, mode),
        ).fetchone()
        if not first_row:
            conn.execute("RELEASE SAVEPOINT fathom_today_eq")
            return None
        baseline = float(first_row["equity"])
        if current_equity is None:
            last_row = conn.execute(
                """
                SELECT cash + mtm_value AS equity
                FROM equity_snapshots
                WHERE strategy = %s AND mode = %s
                ORDER BY ts DESC
                LIMIT 1
                """,
                (strategy, mode),
            ).fetchone()
            conn.execute("RELEASE SAVEPOINT fathom_today_eq")
            if not last_row:
                return None
            return float(last_row["equity"]) - baseline
        conn.execute("RELEASE SAVEPOINT fathom_today_eq")
        return float(current_equity) - baseline
    except Exception:
        try:
            conn.execute("ROLLBACK TO SAVEPOINT fathom_today_eq")
        except Exception:
            conn.rollback()
        return None


def latest_pred_prices(
    conn: psycopg.Connection, market_ids: set[str] | list[str]
) -> dict[str, float]:
    ids = list(market_ids)
    if not ids:
        return {}
    rows = conn.execute(
        """
        SELECT DISTINCT ON (market_id) market_id, yes_price
        FROM (
          SELECT market_id, yes_price, captured_at AS at
          FROM market_snapshots
          WHERE venue = 'polymarket' AND market_id = ANY(%s) AND yes_price IS NOT NULL
          UNION ALL
          SELECT market_id, yes_price, created_at AS at
          FROM candidates
          WHERE venue = 'polymarket' AND market_id = ANY(%s) AND yes_price IS NOT NULL
        ) prices
        ORDER BY market_id, at DESC
        """,
        (ids, ids),
    ).fetchall()
    return {
        str(r["market_id"]): float(r["yes_price"]) for r in rows if r.get("yes_price") is not None
    }


def last_order_age_seconds(
    conn: psycopg.Connection, strategy: str, symbol_or_market: str, mode: str
) -> float | None:
    row = conn.execute(
        """
        SELECT EXTRACT(EPOCH FROM (NOW() - created_at)) AS age
        FROM exec_orders
        WHERE strategy = %s AND symbol_or_market = %s AND mode = %s
          AND status IN ('filled', 'submitted', 'pending')
          AND COALESCE(signal_json ->> 'paper_reset', 'false') <> 'true'
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (strategy, symbol_or_market, mode),
    ).fetchone()
    if not row or row["age"] is None:
        return None
    return float(row["age"])


def count_exec_orders(
    conn: psycopg.Connection,
    *,
    strategy: str,
    mode: str,
    statuses: tuple[str, ...] = ("pending", "submitted"),
) -> int:
    row = conn.execute(
        """
        SELECT COUNT(*)::int AS n FROM exec_orders
        WHERE strategy = %s AND mode = %s AND status = ANY(%s)
        """,
        (strategy, mode, list(statuses)),
    ).fetchone()
    assert row is not None
    return int(row["n"])


def list_recent_exec_orders(conn: psycopg.Connection, *, limit: int = 50) -> list[dict[str, Any]]:
    return list(
        conn.execute(
            "SELECT * FROM exec_orders ORDER BY created_at DESC LIMIT %s",
            (limit,),
        ).fetchall()
    )


def list_open_pred_exec_markets(conn: psycopg.Connection, strategy: str) -> set[str]:
    rows = conn.execute(
        """
        SELECT symbol_or_market FROM exec_positions
        WHERE strategy = %s AND mode = 'paper' AND qty > 0 AND lane = 'PRED'
        """,
        (strategy,),
    ).fetchall()
    return {str(r["symbol_or_market"]) for r in rows}


def upsert_chain_pair(conn: psycopg.Connection, pair: dict[str, Any]) -> None:
    conn.execute(
        """
        INSERT INTO chain_pairs (
          chain_id, pair_address, base_symbol, quote_symbol, dex_id, url,
          price_usd, liquidity_usd, volume_h1, volume_h24,
          price_change_m5, price_change_h1, price_change_h24,
          txns_h1_buys, txns_h1_sells, fdv, pair_created_at, updated_at
        ) VALUES (
          %(chain_id)s, %(pair_address)s, %(base_symbol)s, %(quote_symbol)s, %(dex_id)s, %(url)s,
          %(price_usd)s, %(liquidity_usd)s, %(volume_h1)s, %(volume_h24)s,
          %(price_change_m5)s, %(price_change_h1)s, %(price_change_h24)s,
          %(txns_h1_buys)s, %(txns_h1_sells)s, %(fdv)s, %(pair_created_at)s, NOW()
        )
        ON CONFLICT (chain_id, pair_address) DO UPDATE SET
          base_symbol = EXCLUDED.base_symbol,
          quote_symbol = EXCLUDED.quote_symbol,
          dex_id = EXCLUDED.dex_id,
          url = EXCLUDED.url,
          price_usd = EXCLUDED.price_usd,
          liquidity_usd = EXCLUDED.liquidity_usd,
          volume_h1 = EXCLUDED.volume_h1,
          volume_h24 = EXCLUDED.volume_h24,
          price_change_m5 = EXCLUDED.price_change_m5,
          price_change_h1 = EXCLUDED.price_change_h1,
          price_change_h24 = EXCLUDED.price_change_h24,
          txns_h1_buys = EXCLUDED.txns_h1_buys,
          txns_h1_sells = EXCLUDED.txns_h1_sells,
          fdv = EXCLUDED.fdv,
          pair_created_at = EXCLUDED.pair_created_at,
          updated_at = NOW()
        """,
        {
            "chain_id": pair["chain_id"],
            "pair_address": pair["pair_address"],
            "base_symbol": pair.get("base_symbol") or "",
            "quote_symbol": pair.get("quote_symbol") or "",
            "dex_id": pair.get("dex_id") or "",
            "url": pair.get("url") or "",
            "price_usd": pair.get("price_usd"),
            "liquidity_usd": pair.get("liquidity_usd"),
            "volume_h1": pair.get("volume_h1"),
            "volume_h24": pair.get("volume_h24"),
            "price_change_m5": pair.get("price_change_m5"),
            "price_change_h1": pair.get("price_change_h1"),
            "price_change_h24": pair.get("price_change_h24"),
            "txns_h1_buys": pair.get("txns_h1_buys"),
            "txns_h1_sells": pair.get("txns_h1_sells"),
            "fdv": pair.get("fdv"),
            "pair_created_at": pair.get("pair_created_at"),
        },
    )


def has_recent_chain_signal(
    conn: psycopg.Connection,
    *,
    chain_id: str,
    pair_address: str,
    kind: str,
    cooldown_minutes: int = 60,
) -> bool:
    row = conn.execute(
        """
        SELECT 1
        FROM chain_signals
        WHERE chain_id = %s
          AND pair_address = %s
          AND kind = %s
          AND created_at >= NOW() - (%s * INTERVAL '1 minute')
        LIMIT 1
        """,
        (chain_id, pair_address, kind, int(cooldown_minutes)),
    ).fetchone()
    return row is not None


def insert_chain_signal(
    conn: psycopg.Connection,
    *,
    chain_id: str,
    pair_address: str,
    kind: str,
    score: float,
    reason: str,
    snapshot: dict[str, Any] | None = None,
    entry_price_usd: float | None = None,
) -> int:
    params = {
        "pair_address": pair_address,
        "chain_id": chain_id,
        "kind": kind,
        "score": score,
        "reason": reason,
        "snapshot": json.dumps(snapshot or {}),
        "entry_price_usd": entry_price_usd,
    }
    try:
        conn.execute("SAVEPOINT fathom_chain_sig_insert")
        row = conn.execute(
            """
            INSERT INTO chain_signals
              (pair_address, chain_id, kind, score, reason, snapshot, entry_price_usd)
            VALUES
              (%(pair_address)s, %(chain_id)s, %(kind)s, %(score)s, %(reason)s,
               %(snapshot)s::jsonb, %(entry_price_usd)s)
            RETURNING id
            """,
            params,
        ).fetchone()
        conn.execute("RELEASE SAVEPOINT fathom_chain_sig_insert")
    except Exception:
        try:
            conn.execute("ROLLBACK TO SAVEPOINT fathom_chain_sig_insert")
        except Exception:
            conn.rollback()
        row = conn.execute(
            """
            INSERT INTO chain_signals
              (pair_address, chain_id, kind, score, reason, snapshot)
            VALUES
              (%(pair_address)s, %(chain_id)s, %(kind)s, %(score)s, %(reason)s, %(snapshot)s::jsonb)
            RETURNING id
            """,
            params,
        ).fetchone()
    assert row is not None
    return int(row["id"])


def list_chain_pairs_needing_eval(
    conn: psycopg.Connection, *, limit: int = 20
) -> list[tuple[str, str]]:
    """Return distinct (chain_id, pair_address) with signals due for +1h/+4h/+24h return marks."""
    try:
        conn.execute("SAVEPOINT fathom_chain_need_eval")
        rows = conn.execute(
            """
            SELECT DISTINCT chain_id, pair_address
            FROM chain_signals
            WHERE created_at >= NOW() - INTERVAL '27 hours'
              AND (
                (ret_1h IS NULL
                  AND created_at BETWEEN NOW() - INTERVAL '90 minutes'
                                     AND NOW() - INTERVAL '55 minutes')
                OR (ret_4h IS NULL
                  AND created_at BETWEEN NOW() - INTERVAL '5 hours'
                                     AND NOW() - INTERVAL '230 minutes')
                OR (ret_24h IS NULL
                  AND created_at BETWEEN NOW() - INTERVAL '27 hours'
                                     AND NOW() - INTERVAL '23 hours')
              )
            LIMIT %s
            """,
            (limit,),
        ).fetchall()
        conn.execute("RELEASE SAVEPOINT fathom_chain_need_eval")
        return [(str(r["chain_id"]), str(r["pair_address"])) for r in rows]
    except Exception:
        try:
            conn.execute("ROLLBACK TO SAVEPOINT fathom_chain_need_eval")
        except Exception:
            conn.rollback()
        return []


def backfill_chain_signal_returns(conn: psycopg.Connection) -> dict[str, int]:
    """Backfill +1h/+4h/+24h forward returns on chain_signals from fresh chain_pairs marks."""
    counts = {"ret_1h": 0, "ret_4h": 0, "ret_24h": 0}
    entry_expr = (
        "COALESCE(s.entry_price_usd, NULLIF(s.snapshot->>'price_usd', '')::double precision)"
    )
    # (column, min age before marking, max age to still mark). A price only counts as the
    # +Nh mark if chain_pairs.updated_at falls inside that window, so old signals are never
    # evaluated with a much later price.
    horizons = [
        ("ret_1h", "1 hour", "55 minutes", "90 minutes"),
        ("ret_4h", "4 hours", "230 minutes", "5 hours"),
        ("ret_24h", "24 hours", "23 hours", "27 hours"),
    ]
    try:
        conn.execute("SAVEPOINT fathom_chain_backfill")
        for col, _age_iv, lo_iv, hi_iv in horizons:
            cur = conn.execute(
                f"""
                UPDATE chain_signals s
                SET {col} = (p.price_usd - {entry_expr}) / {entry_expr},
                    entry_price_usd = COALESCE(s.entry_price_usd, {entry_expr}),
                    evaluated_at = NOW()
                FROM chain_pairs p
                WHERE p.chain_id = s.chain_id
                  AND p.pair_address = s.pair_address
                  AND s.{col} IS NULL
                  AND p.updated_at >= s.created_at + INTERVAL '{lo_iv}'
                  AND p.updated_at <= s.created_at + INTERVAL '{hi_iv}'
                  AND p.price_usd IS NOT NULL AND p.price_usd > 0
                  AND {entry_expr} IS NOT NULL AND {entry_expr} > 0
                """
            )
            counts[col] = int(cur.rowcount or 0)
        conn.execute("RELEASE SAVEPOINT fathom_chain_backfill")
    except Exception:
        try:
            conn.execute("ROLLBACK TO SAVEPOINT fathom_chain_backfill")
        except Exception:
            conn.rollback()
    return counts


def settle_pred_exec_positions(
    conn: psycopg.Connection, *, market_id: str, outcome_yes: bool
) -> int:
    """Mark PRED paper positions flat, append settlement fill, and realize PnL."""
    rows = conn.execute(
        """
        SELECT * FROM exec_positions
        WHERE lane = 'PRED' AND mode = 'paper' AND qty > 0 AND symbol_or_market = %s
        """,
        (market_id,),
    ).fetchall()
    n = 0
    for pos in rows:
        qty = float(pos["qty"])
        avg = float(pos["avg_price"])
        # YES shares settle to 1 or 0
        settle_price = 1.0 if outcome_yes else 0.0
        pnl = (settle_price - avg) * qty
        new_realized = float(pos["realized_pnl_usd"]) + pnl
        fill_id = f"settle:{pos['strategy']}:{market_id}"
        try:
            conn.execute("SAVEPOINT fathom_settle_fill")
            inserted = conn.execute(
                """
                INSERT INTO exec_fills (
                  order_id, price, qty, fee_usd, slippage_usd, mode, venue_fill_id,
                  realized_pnl_usd, source, strategy, lane, symbol_or_market, side
                )
                SELECT
                  NULL, %(price)s, %(qty)s, 0, 0, 'paper', %(fill_id)s,
                  %(realized)s, 'settlement', %(strategy)s, 'PRED', %(symbol)s, 'sell'
                WHERE NOT EXISTS (
                  SELECT 1 FROM exec_fills WHERE venue_fill_id = %(fill_id)s
                )
                RETURNING id
                """,
                {
                    "price": settle_price,
                    "qty": qty,
                    "fill_id": fill_id,
                    "realized": pnl,
                    "strategy": pos["strategy"],
                    "symbol": market_id,
                },
            )
            wrote = inserted.fetchone()
            conn.execute("RELEASE SAVEPOINT fathom_settle_fill")
        except Exception:
            try:
                conn.execute("ROLLBACK TO SAVEPOINT fathom_settle_fill")
            except Exception:
                conn.rollback()
            raise
        if wrote is None:
            existing = conn.execute(
                "SELECT 1 FROM exec_fills WHERE venue_fill_id = %s",
                (fill_id,),
            ).fetchone()
            if existing is None:
                raise RuntimeError(f"settlement fill was not recorded for {market_id}")
        upsert_exec_position(
            conn,
            strategy=pos["strategy"],
            lane="PRED",
            symbol_or_market=market_id,
            mode="paper",
            side="flat",
            qty=0.0,
            avg_price=avg,
            realized_pnl_usd=new_realized,
        )
        n += 1
    return n


def latest_backtest_report(conn: psycopg.Connection, strategy: str) -> dict[str, Any] | None:
    try:
        conn.execute("SAVEPOINT fathom_backtest_report")
        row = conn.execute(
            """
            SELECT report FROM backtest_runs
            WHERE strategy = %s
            ORDER BY id DESC
            LIMIT 1
            """,
            (strategy,),
        ).fetchone()
        conn.execute("RELEASE SAVEPOINT fathom_backtest_report")
    except Exception:
        try:
            conn.execute("ROLLBACK TO SAVEPOINT fathom_backtest_report")
        except Exception:
            conn.rollback()
        return None
    if not row:
        return None
    report = row["report"]
    return dict(report) if isinstance(report, dict) else None


def load_kline_history(
    conn: psycopg.Connection,
    *,
    instrument: str,
    interval: str,
    start: datetime,
    end: datetime,
) -> list[dict[str, Any]]:
    try:
        return list(
            conn.execute(
                """
                SELECT open_time, close_time, close, open
                FROM kline_history
                WHERE instrument = %(instrument)s AND interval = %(interval)s
                  AND close_time >= %(start)s AND close_time <= %(end)s
                ORDER BY open_time
                """,
                {
                    "instrument": instrument,
                    "interval": interval,
                    "start": start,
                    "end": end,
                },
            ).fetchall()
        )
    except Exception:
        conn.rollback()
        return []


def insert_kline_history(conn: psycopg.Connection, rows: list[dict[str, Any]]) -> int:
    if not rows:
        return 0
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO kline_history (instrument, interval, open_time, close_time, close, open)
            VALUES (%(instrument)s, %(interval)s, %(open_time)s, %(close_time)s, %(close)s,
                    %(open)s)
            ON CONFLICT (instrument, interval, open_time) DO UPDATE
              SET open = EXCLUDED.open
              WHERE kline_history.open IS NULL AND EXCLUDED.open IS NOT NULL
            """,
            [{"open": None, **row} for row in rows],
        )
    return len(rows)


def insert_quote_history(conn: psycopg.Connection, rows: list[dict[str, Any]]) -> int:
    if not rows:
        return 0
    payload = [{**row, "book": json.dumps(row["book"])} for row in rows]
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO quote_history (instrument, ts, bid, ask, mid, book)
            VALUES (%(instrument)s, %(ts)s, %(bid)s, %(ask)s, %(mid)s, %(book)s::jsonb)
            ON CONFLICT (instrument, ts) DO NOTHING
            """,
            payload,
        )
    return len(rows)


def list_recent_pred_markets(
    conn: psycopg.Connection, *, hours: int, limit: int
) -> list[dict[str, Any]]:
    """Polymarket markets seen as candidates recently and not yet past their end time."""
    return list(
        conn.execute(
            """
            SELECT m.market_id, m.raw
            FROM markets m
            JOIN (
              SELECT market_id, MAX(created_at) AS last_seen
              FROM candidates
              WHERE venue = 'polymarket'
                AND created_at >= NOW() - (%(hours)s || ' hours')::interval
              GROUP BY market_id
            ) c ON c.market_id = m.market_id
            WHERE m.venue = 'polymarket'
              AND (m.end_time IS NULL OR m.end_time > NOW())
            ORDER BY c.last_seen DESC
            LIMIT %(limit)s
            """,
            {"hours": str(hours), "limit": limit},
        ).fetchall()
    )


def insert_backtest_run(
    conn: psycopg.Connection,
    *,
    strategy: str,
    strategy_version: str,
    started_at: datetime,
    finished_at: datetime,
    params: dict[str, Any],
    report: dict[str, Any],
) -> int | None:
    try:
        row = conn.execute(
            """
            INSERT INTO backtest_runs (
              strategy, strategy_version, started_at, finished_at, params, report
            ) VALUES (
              %(strategy)s, %(version)s, %(started)s, %(finished)s,
              %(params)s::jsonb, %(report)s::jsonb
            )
            RETURNING id
            """,
            {
                "strategy": strategy,
                "version": strategy_version,
                "started": started_at,
                "finished": finished_at,
                "params": json.dumps(params),
                "report": json.dumps(report),
            },
        ).fetchone()
    except Exception:
        conn.rollback()
        return None
    if row is None:
        return None
    return int(row["id"])
