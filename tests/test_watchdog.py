from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fathom.jobs.watchdog import (
    THRESHOLD_MINUTES,
    WatchdogState,
    find_stalled,
    run_watchdog,
)

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)


def _row(name: str, minutes_ago: float, status: str = "ok") -> dict:
    ts = NOW - timedelta(minutes=minutes_ago)
    return {"job_name": name, "status": status, "started_at": ts, "finished_at": ts}


def test_find_stalled_uses_per_job_thresholds():
    rows = [
        _row("scan", THRESHOLD_MINUTES["scan"] + 1),
        _row("settle", THRESHOLD_MINUTES["settle"] - 1),
        _row("chain_scan", THRESHOLD_MINUTES["chain_scan"] + 5),
    ]
    stalled = find_stalled(rows, NOW)
    assert [s["job"] for s in stalled] == ["scan", "chain_scan"]
    assert stalled[0]["age_minutes"] > THRESHOLD_MINUTES["scan"]


def test_never_run_jobs_are_not_reported_and_unfinished_runs_use_start_time():
    assert find_stalled([], NOW) == []
    started_only = {
        "job_name": "scan",
        "status": "running",
        "started_at": NOW - timedelta(minutes=THRESHOLD_MINUTES["scan"] + 10),
        "finished_at": None,
    }
    assert [s["job"] for s in find_stalled([started_only], NOW)] == ["scan"]


class _Notifier:
    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self.sent: list[str] = []

    def send_text(self, text: str):
        self.sent.append(text)
        return {"ok": True}


def test_alert_is_sent_once_per_cooldown_window():
    rows = [_row("scan", 500)]
    state = WatchdogState()
    notifier = _Notifier()
    assert run_watchdog(rows, notifier, state, NOW) == ["scan"]
    assert run_watchdog(rows, notifier, state, NOW + timedelta(hours=5, minutes=59)) == []
    assert run_watchdog(rows, notifier, state, NOW + timedelta(hours=6, minutes=1)) == ["scan"]
    assert len(notifier.sent) == 2
    assert "scan" in notifier.sent[0]


def test_recovered_job_clears_cooldown_so_the_next_stall_alerts_again():
    state = WatchdogState()
    notifier = _Notifier()
    run_watchdog([_row("scan", 500)], notifier, state, NOW)
    run_watchdog([_row("scan", 5)], notifier, state, NOW + timedelta(hours=1))
    assert run_watchdog([_row("scan", 500)], notifier, state, NOW + timedelta(hours=2)) == ["scan"]


def test_disabled_notifier_does_not_consume_the_cooldown():
    state = WatchdogState()
    off = _Notifier(enabled=False)
    assert run_watchdog([_row("scan", 500)], off, state, NOW) == []
    on = _Notifier()
    assert run_watchdog([_row("scan", 500)], on, state, NOW) == ["scan"]


def test_failed_send_is_retried_next_check():
    class Flaky(_Notifier):
        def send_text(self, text: str):
            raise RuntimeError("telegram down")

    state = WatchdogState()
    assert run_watchdog([_row("scan", 500)], Flaky(), state, NOW) == []
    assert run_watchdog([_row("scan", 500)], _Notifier(), state, NOW) == ["scan"]


def test_telegram_send_text_posts_plain_message():
    import json

    import httpx

    from fathom.core.config import Settings
    from fathom.notify.telegram import TelegramNotifier

    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append({"url": str(request.url), "body": json.loads(request.content)})
        return httpx.Response(200, json={"ok": True})

    settings = Settings.model_validate({"TELEGRAM_BOT_TOKEN": "t", "TELEGRAM_CHAT_ID": "42"})
    notifier = TelegramNotifier(
        settings, client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    assert notifier.send_text("hello") == {"ok": True}
    assert seen[0]["url"].endswith("/bott/sendMessage")
    assert seen[0]["body"]["chat_id"] == "42"
    assert "reply_markup" not in seen[0]["body"]
    assert TelegramNotifier(Settings()).send_text("x") is None
