import httpx

from fathom.core.config import Settings
from fathom.core.models import Candidate
from fathom.research.client import OpenCodeGoClient, chat_completions_url, is_openrouter_base


def test_chat_url_openrouter():
    assert (
        chat_completions_url("https://openrouter.ai/api/v1")
        == "https://openrouter.ai/api/v1/chat/completions"
    )


def test_chat_url_opencode():
    assert (
        chat_completions_url("https://opencode.ai/inference/go")
        == "https://opencode.ai/inference/go/v1/chat/completions"
    )


def test_is_openrouter():
    assert is_openrouter_base("https://openrouter.ai/api/v1")
    assert not is_openrouter_base("https://opencode.ai/inference/go")


def test_openrouter_skips_triage():
    settings = Settings.model_validate(
        {
            "OPENCODE_API_KEY": "sk-or-test",
            "OPENCODE_GO_BASE": "https://openrouter.ai/api/v1",
            "OPENCODE_CHAT_MODEL": "openrouter/free",
        }
    )
    client = OpenCodeGoClient(settings)
    cand = Candidate(
        venue="polymarket",
        market_id="m1",
        question="Q?",
        yes_price=0.4,
        strategy="polymarket_prob",
        strategy_version="v0.1.0",
    )
    worth, cost = client.triage_worth_estimating(cand)
    assert worth is True
    assert cost == 0.0


def test_openrouter_estimate_chat_completions():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        return httpx.Response(
            200,
            json={
                "model": "fixed/model:free",
                "choices": [
                    {
                        "message": {
                            "content": (
                                '{"p": 0.6, "rationale": "edge", '
                                '"counterargument": "risk", "confidence": 0.5}'
                            )
                        }
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 20},
            },
        )

    settings = Settings.model_validate(
        {
            "OPENCODE_API_KEY": "sk-or-test",
            "OPENCODE_GO_BASE": "https://openrouter.ai/api/v1",
            "OPENCODE_CHAT_MODEL": "fixed/model:free",
        }
    )
    from fathom.research.news import GdeltNews

    news = GdeltNews(
        httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={}))),
        min_interval_s=0,
    )
    client = OpenCodeGoClient(
        settings, client=httpx.Client(transport=httpx.MockTransport(handler)), news=news
    )
    cand = Candidate(
        venue="polymarket",
        market_id="m1",
        question="Q?",
        yes_price=0.4,
        liquidity=5000,
        volume_24h=2000,
        hours_to_end=48,
        category="crypto",
        yes_outcome="Q is true.",
        strategy="polymarket_prob",
        strategy_version="v0.1.0",
    )
    result = client.estimate(cand)
    assert result.estimate is not None
    assert result.estimate.p == 0.6
    assert captured["url"].endswith("/api/v1/chat/completions")
    assert captured["headers"].get("authorization") == "Bearer sk-or-test"
