import httpx

from fathom.core.config import Settings
from fathom.research.client import OpenCodeGoClient
from fathom.research.news import GdeltNews
from fathom.research.stop import pred_stop_decision
from test_pred_ab import _candidate


def test_gdelt_failure_uses_google_news():
    calls = []

    def handler(req):
        calls.append(req.url.host)
        if req.url.host == "api.gdeltproject.org":
            return httpx.Response(429)
        return httpx.Response(
            200,
            text="""<rss><channel>
            <item><title>Storm approaches coast</title>
            <pubDate>Mon, 28 Dec 2026 10:00:00 GMT</pubDate></item>
            <item><title>Polymarket traders give 40% chance</title></item>
            </channel></rss>""",
        )

    news = GdeltNews(httpx.Client(transport=httpx.MockTransport(handler)), min_interval_s=0)
    first = news.fetch("Will storm hit Florida?")
    assert first.status == "ok"
    assert first.source == "google_news"
    assert first.headlines == ["2026-12-28: Storm approaches coast"]
    second = news.fetch("Will election happen France?")
    assert second.source == "google_news"
    assert calls.count("api.gdeltproject.org") == 1


def test_different_returned_model_discards_forecast():
    from fathom.research.news import NewsResult

    class News:
        def fetch(self, _q):
            return NewsResult(headlines=["News"])

    def handler(_req):
        return httpx.Response(
            200,
            json={
                "model": "other/model:free",
                "choices": [
                    {
                        "message": {
                            "content": (
                                '{"p":0.6,"rationale":"r",'
                                '"counterargument":"c","confidence":0.5}'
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
            "OPENCODE_CHAT_MODEL": "fixed/model:free",
        }
    )
    client = OpenCodeGoClient(
        settings, client=httpx.Client(transport=httpx.MockTransport(handler)), news=News()
    )
    result = client.estimate(_candidate())
    assert result.estimate is None
    assert result.error == "model_mismatch:other/model:free"


def test_pred_stops_after_100_markets_without_skill():
    def rows(n, ai):
        return [
            {
                "market_id": str(i),
                "forecast_id": i,
                "prompt_version": "v0.3.0",
                "brier_ai": ai,
                "brier_market": 0.2,
                "settled_at": f"{i:04d}",
            }
            for i in range(n)
        ]

    assert not pred_stop_decision(rows(99, 0.3))["stopped"]
    assert pred_stop_decision(rows(100, 0.3))["stopped"]
    assert pred_stop_decision(rows(100, 0.2))["stopped"]
    assert not pred_stop_decision(rows(100, 0.1))["stopped"]
