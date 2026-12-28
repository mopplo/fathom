from __future__ import annotations

from html import escape
from typing import Any

import httpx

from fathom.core.config import Settings, get_settings


class TelegramNotifier:
    def __init__(
        self,
        settings: Settings | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._client = client
        self._owns_client = client is None

    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=30.0)
        return self._client

    def close(self) -> None:
        if self._owns_client and self._client is not None:
            self._client.close()
            self._client = None

    @property
    def enabled(self) -> bool:
        return bool(self.settings.telegram_bot_token and self.settings.telegram_chat_id)

    def send_text(self, text: str) -> dict[str, Any] | None:
        """Plain HTML message with no buttons, for operational alerts."""
        if not self.enabled:
            return None
        url = f"https://api.telegram.org/bot{self.settings.telegram_bot_token}/sendMessage"
        resp = self._http().post(
            url,
            json={
                "chat_id": self.settings.telegram_chat_id,
                "text": text,
                "parse_mode": "HTML",
            },
        )
        _raise_for_status(resp)
        return resp.json()

    def send_candidate(
        self,
        *,
        decision_id: int,
        question: str,
        p: float,
        m: float,
        size_usd: float,
        risk_reason: str,
        rationale: str,
    ) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        text = (
            f"<b>Fathom candidate</b>\n"
            f"{escape(question)}\n"
            f"p={p:.3f} m={m:.3f} size=${size_usd:.2f}\n"
            f"risk: {escape(risk_reason)}\n"
            f"{escape(rationale[:500])}"
        )
        keyboard = {
            "inline_keyboard": [
                [
                    {
                        "text": "Take",
                        "callback_data": f"take:{decision_id}",
                    },
                    {
                        "text": "Skip",
                        "callback_data": f"skip:{decision_id}",
                    },
                ]
            ]
        }
        payload = {
            "chat_id": self.settings.telegram_chat_id,
            "text": text,
            "parse_mode": "HTML",
            "reply_markup": keyboard,
        }
        url = f"https://api.telegram.org/bot{self.settings.telegram_bot_token}/sendMessage"
        resp = self._http().post(url, json=payload)
        _raise_for_status(resp)
        return resp.json()


def _raise_for_status(resp: httpx.Response) -> None:
    from fathom.core.redact import redact

    try:
        resp.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise httpx.HTTPStatusError(
            redact(str(exc)), request=exc.request, response=exc.response
        ) from None
