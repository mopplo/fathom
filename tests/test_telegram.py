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


def test_logs_and_errors_hide_telegram_token():
    import io
    import logging

    import httpx
    import pytest

    token = "123456789:TEST_secret-token_abcdefghijklmnop"
    settings = Settings.model_validate(
        {"TELEGRAM_BOT_TOKEN": token, "TELEGRAM_CHAT_ID": "1"}
    )
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    log = logging.getLogger("httpx")
    old_level = log.level
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    try:
        client = httpx.Client(
            transport=httpx.MockTransport(lambda r: httpx.Response(401, json={"ok": False}))
        )
        notifier = TelegramNotifier(settings, client=client)
        with pytest.raises(httpx.HTTPStatusError) as err:
            notifier.send_text("hello")
        assert token not in str(err.value)
        try:
            raise RuntimeError(f"failed https://api.telegram.org/bot{token}/sendMessage")
        except RuntimeError:
            log.exception("request failed for %s", token)
    finally:
        log.removeHandler(handler)
        log.setLevel(old_level)
    output = stream.getvalue()
    assert token not in output
    assert "[REDACTED]" in output
