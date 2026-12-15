from __future__ import annotations

import os

import pytest

from fathom.core.config import get_settings
from fathom.db.connection import connect

TABLES = (
    "outcomes, trades, decisions, forecasts, candidates, market_snapshots, markets, "
    "paper_fills, paper_positions, llm_usage, job_runs, "
    "exec_fills, exec_orders, exec_positions, exec_controls, "
    "chain_signals, chain_pairs"
)


@pytest.fixture
def test_settings(monkeypatch):
    url = os.environ.get("FATHOM_TEST_DATABASE_URL")
    if not url:
        pytest.skip("FATHOM_TEST_DATABASE_URL not set")
    monkeypatch.setenv("DATABASE_URL", url)
    get_settings.cache_clear()
    settings = get_settings()
    with connect(settings) as conn:
        conn.execute(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE")
        conn.commit()
    yield settings
    get_settings.cache_clear()
