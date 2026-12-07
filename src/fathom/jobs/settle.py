from __future__ import annotations

import logging
import sys

from fathom.adapters.polymarket import PolymarketAdapter
from fathom.core.config import get_settings
from fathom.db import repos
from fathom.db.connection import connection
from fathom.settle.metrics import brier_score

logger = logging.getLogger("fathom.settle")


def run() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = get_settings()
    adapter = PolymarketAdapter(settings)
    detail: dict = {"settled": 0, "open": 0, "unknown": 0}

    try:
        with connection(settings) as conn:
            job_id = repos.start_job_run(conn, "settle")
            conn.commit()
            try:
                rows = repos.list_unsettled_forecasts(conn)
                for row in rows:
                    res = adapter.resolution(row["market_id"])
                    if res is None:
                        detail["open"] += 1
                        continue
                    if res.outcome == "unknown":
                        detail["unknown"] += 1
                        continue
                    outcome_yes = res.outcome == "yes"
                    brier_ai = brier_score(float(row["p"]), outcome_yes)
                    brier_m = brier_score(float(row["m"]), outcome_yes)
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
                repos.finish_job_run(conn, job_id, status="ok", detail=detail)
                conn.commit()
                logger.info("settle done: %s", detail)
                return 0
            except Exception as exc:
                repos.finish_job_run(conn, job_id, status="error", detail=detail, error=str(exc))
                conn.commit()
                logger.exception("settle failed")
                return 1
    finally:
        adapter.close()


def main() -> None:
    sys.exit(run())


if __name__ == "__main__":
    main()
