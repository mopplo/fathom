from __future__ import annotations

import logging
import sys

from fathom.adapters.cex_spot import CexSpotAdapter
from fathom.core.config import get_settings
from fathom.db import repos
from fathom.db.connection import connection
from fathom.paper.engine import PaperEngine, ma_crossover_signal

logger = logging.getLogger("fathom.cex_paper")


def run() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = get_settings()
    adapter = CexSpotAdapter(settings)
    detail: dict = {"signals": 0, "fills": 0}

    try:
        with connection(settings) as conn:
            job_id = repos.start_job_run(conn, "cex_paper")
            conn.commit()
            try:
                engine = PaperEngine(conn, settings)
                for symbol in settings.paper_symbol_list:
                    klines = adapter.get_klines(
                        symbol, interval="1h", limit=max(settings.paper_ma_slow + 5, 60)
                    )
                    closes = [float(row[4]) for row in klines]
                    signal = ma_crossover_signal(
                        symbol,
                        closes,
                        fast=settings.paper_ma_fast,
                        slow=settings.paper_ma_slow,
                    )
                    if signal is None:
                        continue
                    detail["signals"] += 1
                    fill = engine.apply_signal(signal)
                    if fill:
                        detail["fills"] += 1
                        logger.info("paper fill: %s", fill)
                repos.finish_job_run(conn, job_id, status="ok", detail=detail)
                conn.commit()
                return 0
            except Exception as exc:
                repos.finish_job_run(conn, job_id, status="error", detail=detail, error=str(exc))
                conn.commit()
                logger.exception("cex_paper failed")
                return 1
    finally:
        adapter.close()


def main() -> None:
    sys.exit(run())


if __name__ == "__main__":
    main()
