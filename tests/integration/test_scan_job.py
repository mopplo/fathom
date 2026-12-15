from __future__ import annotations

import json
from pathlib import Path

from fathom.adapters.polymarket import PolymarketAdapter
from fathom.core.models import ForecastEstimate
from fathom.db import repos
from fathom.db.connection import connect
from fathom.jobs import scan as scan_job
from fathom.research.client import ResearchResult

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "polymarket_markets.json"


class FakeResearch:
    def __init__(self, *, fail_market: str | None = None):
        self.fail_market = fail_market
        self.calls = 0

    def triage_worth_estimating(self, candidate):
        return True, 0.01

    def estimate(self, candidate):
        self.calls += 1
        if self.fail_market and candidate.market_id == self.fail_market:
            raise RuntimeError("boom")
        return ResearchResult(
            estimate=ForecastEstimate(
                p=0.55,
                rationale="ok",
                counterargument="maybe not",
                confidence=0.5,
            ),
            triaged_in=True,
            model="fake",
            prompt_version="v0",
            tokens_in=1,
            tokens_out=1,
            cost_usd=0.01,
        )

    def close(self):
        return None


class FakeNotifier:
    def send_candidate(self, **_kwargs):
        raise RuntimeError("telegram down")

    def close(self):
        return None


def test_scan_survives_notify_failure_and_records_usage(test_settings, monkeypatch):
    monkeypatch.setenv("OPENCODE_API_KEY", "")
    get_settings = __import__("fathom.core.config", fromlist=["get_settings"]).get_settings
    get_settings.cache_clear()
    payload = json.loads(FIXTURES.read_text())
    # Keep only mid-price markets that pass filters loosely
    adapter = PolymarketAdapter(test_settings, markets_payload=payload)
    research = FakeResearch()
    code = scan_job.run(
        adapter=adapter,
        research=research,
        notifier=FakeNotifier(),
        settings=test_settings,
    )
    assert code == 0
    with connect(test_settings) as conn:
        job = conn.execute(
            "SELECT status, detail FROM job_runs WHERE job_name='scan' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert job["status"] == "ok"
        detail = job["detail"]
        assert detail.get("forecasts", 0) > 0
        assert detail.get("notify_errors", 0) > 0
        spend = repos.get_llm_spend_today(conn)
        assert spend > 0


def test_scan_cooldown_skips_repeat_forecast(test_settings, monkeypatch):
    monkeypatch.setenv("OPENCODE_API_KEY", "")
    get_settings = __import__("fathom.core.config", fromlist=["get_settings"]).get_settings
    get_settings.cache_clear()
    payload = json.loads(FIXTURES.read_text())
    adapter = PolymarketAdapter(test_settings, markets_payload=payload)
    research = FakeResearch()
    assert (
        scan_job.run(
            adapter=adapter,
            research=research,
            notifier=FakeNotifier(),
            settings=test_settings,
        )
        == 0
    )
    with connect(test_settings) as conn:
        n1 = conn.execute("SELECT COUNT(*)::int AS n FROM forecasts").fetchone()["n"]
    assert (
        scan_job.run(
            adapter=adapter,
            research=research,
            notifier=FakeNotifier(),
            settings=test_settings,
        )
        == 0
    )
    with connect(test_settings) as conn:
        n2 = conn.execute("SELECT COUNT(*)::int AS n FROM forecasts").fetchone()["n"]
        job = conn.execute(
            "SELECT detail FROM job_runs WHERE job_name='scan' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert n2 == n1
        assert job["detail"].get("skipped_recent", 0) > 0
