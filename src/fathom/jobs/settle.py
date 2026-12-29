from __future__ import annotations

import logging
import sys
from typing import Any

from fathom.adapters.polymarket import PolymarketAdapter
from fathom.core.config import Settings, get_settings
from fathom.db import repos
from fathom.db.connection import connection
from fathom.settle.metrics import brier_score

logger = logging.getLogger("fathom.settle")


def run(*, adapter: Any | None = None, settings: Settings | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = settings or get_settings()
    owns_adapter = adapter is None
    adapter = adapter or PolymarketAdapter(settings)
    detail: dict = {
        "settled": 0,
        "open": 0,
        "unknown": 0,
        "lookup_errors": 0,
        "trades_settled": 0,
    }

    try:
        with connection(settings) as conn:
            job_id = repos.start_job_run(conn, "settle")
            conn.commit()
            try:
                rows = repos.list_unsettled_forecasts(conn)
                resolutions: dict[str, Any] = {}
                for row in rows:
                    market_id = str(row["market_id"])
                    try:
                        if market_id not in resolutions:
                            resolutions[market_id] = adapter.resolution(market_id)
                        res = resolutions[market_id]
                    except Exception:
                        detail["lookup_errors"] += 1
                        logger.exception("resolution lookup failed for %s", row["market_id"])
                        continue
                    if res is None:
                        detail["open"] += 1
                        continue
                    if res.outcome == "unknown":
                        detail["unknown"] += 1
                        continue
                    outcome_yes = res.outcome == "yes"
                    brier_ai = brier_score(float(row["p"]), outcome_yes)
                    brier_m = brier_score(float(row["m"]), outcome_yes)
                    settled_pos = repos.settle_pred_exec_positions(
                        conn, market_id=row["market_id"], outcome_yes=outcome_yes
                    )
                    repos.insert_outcome(
                        conn,
                        forecast_id=int(row["id"]),
                        venue=row["venue"],
                        market_id=row["market_id"],
                        outcome=res.outcome,
                        pnl_usd=None,
                        brier_ai=brier_ai,
                        brier_market=brier_m,
                        strategy=row["strategy"],
                        strategy_version=row["strategy_version"],
                    )
                    detail["settled"] += 1
                    detail["exec_positions_settled"] = (
                        detail.get("exec_positions_settled", 0) + settled_pos
                    )

                for market in repos.list_unsettled_trade_markets(conn):
                    try:
                        res = adapter.resolution(str(market["market_id"]))
                    except Exception:
                        detail["lookup_errors"] += 1
                        logger.exception(
                            "trade resolution lookup failed for %s", market["market_id"]
                        )
                        continue
                    if res is None or res.outcome == "unknown":
                        continue
                    n = repos.settle_trades(
                        conn,
                        venue=str(market["venue"]),
                        market_id=str(market["market_id"]),
                        outcome=res.outcome,
                    )
                    detail["trades_settled"] += n

                repos.finish_job_run(conn, job_id, status="ok", detail=detail)
                conn.commit()
                logger.info("settle done: %s", detail)
                return 0
            except Exception as exc:
                logger.exception("settle failed")
                try:
                    conn.rollback()
                    repos.finish_job_run(
                        conn, job_id, status="error", detail=detail, error=str(exc)
                    )
                    conn.commit()
                except Exception:
                    logger.exception("failed to record settle job error after rollback")
                return 1
    finally:
        if owns_adapter:
            adapter.close()


def main() -> None:
    sys.exit(run())


if __name__ == "__main__":
    main()
