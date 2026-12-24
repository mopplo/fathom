from __future__ import annotations

import json
from pathlib import Path

from fathom.adapters.polymarket import PolymarketAdapter
from fathom.core.config import Settings, get_settings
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

    def estimate(self, candidate, variant="informed"):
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


def _scan_settings(base: Settings) -> Settings:
    # Fixture markets end in 2099; default MAX_HOURS_TO_END=90d rejects them all.
    return base.model_copy(
        update={
            "max_hours_to_end": 365.0 * 24.0 * 100.0,
            "telegram_bot_token": "tok",
            "telegram_chat_id": "1",
        }
    )


def test_scan_survives_notify_failure_and_records_usage(test_settings, monkeypatch):
    monkeypatch.setenv("OPENCODE_API_KEY", "")
    get_settings.cache_clear()
    settings = _scan_settings(test_settings)
    payload = json.loads(FIXTURES.read_text())
    adapter = PolymarketAdapter(settings, markets_payload=payload)
    research = FakeResearch()
    code = scan_job.run(
        adapter=adapter,
        research=research,
        notifier=FakeNotifier(),
        settings=settings,
    )
    assert code == 0
    with connect(settings) as conn:
        job = conn.execute(
            "SELECT status, detail FROM job_runs WHERE job_name='scan' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert job["status"] == "ok"
        detail = job["detail"]
        assert detail.get("candidates", 0) > 0, detail
        assert detail.get("forecasts", 0) > 0, detail
        assert detail.get("notify_errors", 0) > 0, detail
        spend = repos.get_llm_spend_today(conn)
        assert spend > 0


def test_scan_cooldown_skips_repeat_forecast(test_settings, monkeypatch):
    monkeypatch.setenv("OPENCODE_API_KEY", "")
    get_settings.cache_clear()
    settings = _scan_settings(test_settings)
    payload = json.loads(FIXTURES.read_text())
    adapter = PolymarketAdapter(settings, markets_payload=payload)
    research = FakeResearch()
    assert (
        scan_job.run(
            adapter=adapter,
            research=research,
            notifier=FakeNotifier(),
            settings=settings,
        )
        == 0
    )
    with connect(settings) as conn:
        n1 = conn.execute("SELECT COUNT(*)::int AS n FROM forecasts").fetchone()["n"]
        assert n1 > 0
    assert (
        scan_job.run(
            adapter=adapter,
            research=research,
            notifier=FakeNotifier(),
            settings=settings,
        )
        == 0
    )
    with connect(settings) as conn:
        n2 = conn.execute("SELECT COUNT(*)::int AS n FROM forecasts").fetchone()["n"]
        job = conn.execute(
            "SELECT detail FROM job_runs WHERE job_name='scan' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert n2 == n1
        assert job["detail"].get("skipped_recent", 0) > 0, job["detail"]
