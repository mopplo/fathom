from __future__ import annotations

import json

import httpx
import pytest

from fathom.core.config import Settings
from fathom.core.models import Candidate, Market
from fathom.research.client import OpenCodeGoClient
from fathom.research.news import GdeltNews
from fathom.research.prompts import with_market_context, yes_meaning


def _market(**raw) -> Market:
    base = {
        "outcomes": '["Yes", "No"]',
        "description": "Resolves Yes if the Federal Reserve cuts rates.",
        "events": [{"title": "Fed Decision"}],
    }
    base.update(raw)
    return Market(
        venue="polymarket",
        market_id="m1",
        question="Will the Federal Reserve cut rates?",
        raw=base,
    )


def _candidate(market: Market) -> Candidate:
    c = Candidate(
        venue="polymarket",
        market_id="m1",
        question=market.question,
        yes_price=0.4321,
        strategy="polymarket_prob",
        strategy_version="v0.1.0",
    )
    return with_market_context(c, market)


def _client(news_handler, seen):
    def llm(request):
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "model": "provider/actual-model:free",
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                            {
                                "p": 0.6,
                                "rationale": "r",
                                "counterargument": "c",
                                "confidence": 0.5,
                            }
                        )
                        }
                    }
                ],
            },
        )

    settings = Settings.model_validate(
        {
            "OPENCODE_API_KEY": "k",
            "OPENCODE_GO_BASE": "https://openrouter.ai/api/v1",
            "OPENCODE_CHAT_MODEL": "provider/actual-model:free",
        }
    )
    return OpenCodeGoClient(
        settings,
        client=httpx.Client(transport=httpx.MockTransport(llm)),
        news=GdeltNews(
            httpx.Client(transport=httpx.MockTransport(news_handler)), min_interval_s=0
        ),
    )


@pytest.mark.parametrize("variant", ["informed", "blind"])
def test_both_arms_receive_rules_and_news(variant):
    seen: list[dict] = []

    def news(_request):
        return httpx.Response(
            200,
            json={
                "articles": [
                    {"title": "Federal Reserve signals patience", "seendate": "20261227T120000Z"},
                    {"title": "Polymarket traders give 43% chance", "seendate": "20261227T120000Z"},
                ]
            },
        )

    result = _client(news, seen).estimate(_candidate(_market()), variant=variant)
    text = seen[0]["messages"][1]["content"]
    assert "Current date:" in text
    assert "Federal Reserve cuts rates" in text
    assert "YES means:" in text
    assert "Fed Decision" in text
    assert "2026-12-27: Federal Reserve signals patience" in text
    assert "Polymarket traders" not in text
    assert ("0.4321" in text) == (variant == "informed")
    assert result.model == "provider/actual-model:free"
    assert result.news_status == "ok"


def test_news_failure_still_forecasts_and_records_missing_news():
    seen: list[dict] = []
    result = _client(lambda r: httpx.Response(429, text="rate limited"), seen).estimate(
        _candidate(_market())
    )
    assert result.estimate is not None
    assert result.news_status == "error"
    assert result.prompt_version == "v0.3.0-nonews"
    assert "Unavailable" in seen[0]["messages"][1]["content"]


@pytest.mark.parametrize("outcomes", [None, "bad", '["Yes"]', '["No", "Yes"]', '["A","A"]'])
def test_unknown_yes_outcome_skips_model(outcomes):
    seen: list[dict] = []
    market = _market(outcomes=outcomes)
    assert yes_meaning(market) is None
    result = _client(lambda r: httpx.Response(200, json={}), seen).estimate(_candidate(market))
    assert result.estimate is None
    assert result.error == "unknown_yes_outcome"
    assert seen == []


def test_named_first_outcome_is_yes():
    meaning = yes_meaning(_market(outcomes='["Lakers", "Celtics"]'))
    assert meaning is not None and '"Lakers"' in meaning
