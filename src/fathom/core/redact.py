from __future__ import annotations

import logging
import os
import re
import threading

_URL = re.compile(
    r"(api\.telegram\.org(?::\d+)?/(?:file/)?bot)[^/\s'\"<>]+",
    re.IGNORECASE,
)
_ENCODED = re.compile(
    r"(api\.telegram\.org%2F(?:file%2F)?bot)(?:(?!%2F)[^\s'\"<>&])+",
    re.IGNORECASE,
)
_secrets: set[str] = set()
_lock = threading.Lock()
_installed = False


def register_secret(secret: str | None) -> None:
    if secret:
        _secrets.add(str(secret))


def redact(text: str) -> str:
    out = _URL.sub(r"\1[REDACTED]", text)
    out = _ENCODED.sub(r"\1[REDACTED]", out)
    secrets = set(_secrets)
    env = os.environ.get("TELEGRAM_BOT_TOKEN")
    if env:
        secrets.add(env)
    for secret in secrets:
        if len(secret) >= 8 and secret in out:
            out = out.replace(secret, "[REDACTED]")
    return out


def install_log_redaction() -> None:
    """Redact Telegram credentials from messages, arguments and tracebacks."""
    global _installed
    with _lock:
        if _installed:
            return
        previous = logging.getLogRecordFactory()

        def factory(*args, **kwargs):
            record = previous(*args, **kwargs)
            try:
                message = record.getMessage()
            except Exception:  # noqa: BLE001 — preserve normal logging error behavior
                return record
            cleaned = redact(message)
            if cleaned != message:
                record.msg = cleaned
                record.args = ()
            return record

        logging.setLogRecordFactory(factory)

        original_format = logging.Formatter.format

        def format_record(self: logging.Formatter, record: logging.LogRecord) -> str:
            return redact(original_format(self, record))

        logging.Formatter.format = format_record  # type: ignore[method-assign]
        _installed = True
