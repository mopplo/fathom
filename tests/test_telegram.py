from fathom.core.config import Settings
from fathom.notify.telegram import TelegramNotifier


def test_send_candidate_escapes_html():
    import httpx

    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = request.content.decode()
        return httpx.Response(200, json={"ok": True})

    transport = httpx.MockTransport(handler)
    client = httpx.Client(transport=transport)
    settings = Settings.model_validate(
        {
            "TELEGRAM_BOT_TOKEN": "tok",
            "TELEGRAM_CHAT_ID": "1",
        }
    )
    notifier = TelegramNotifier(settings, client=client)
    notifier.send_candidate(
        decision_id=9,
        question="Will A < B & C?",
        p=0.6,
        m=0.4,
        size_usd=10.0,
        risk_reason="ok",
        rationale="p<50% maybe",
    )
    body = captured["body"]
    assert "A &lt; B &amp; C" in body
    assert "p&lt;50%" in body
