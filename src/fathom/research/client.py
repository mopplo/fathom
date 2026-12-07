from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import httpx

from fathom.core.config import Settings, get_settings
from fathom.core.models import Candidate, ForecastEstimate
from fathom.research.estimate import parse_estimate_json
from fathom.research.prompts import ESTIMATE_SYSTEM, ESTIMATE_USER_TEMPLATE, PROMPT_VERSION


@dataclass
class ResearchResult:
    estimate: ForecastEstimate | None
    triaged_in: bool
    model: str
    prompt_version: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    raw_text: str | None = None
    error: str | None = None


class OpenCodeGoClient:
    def __init__(
        self,
        settings: Settings | None = None,
        client: httpx.Client | None = None,
        *,
        session_id: str | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._client = client
        self._owns_client = client is None
        self.session_id = session_id or f"fathom-{uuid.uuid4()}"

    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=60.0)
        return self._client

    def close(self) -> None:
        if self._owns_client and self._client is not None:
            self._client.close()
            self._client = None

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.settings.opencode_api_key}",
            "Content-Type": "application/json",
            "User-Agent": self.settings.llm_user_agent,
            "x-opencode-session": self.session_id,
        }

    def triage_worth_estimating(self, candidate: Candidate) -> tuple[bool, float]:
        """Return (worth_it, cost_usd). Uses decision endpoint when key present.

        If no API key, returns True with zero cost (offline / dry path).
        """
        if not self.settings.opencode_api_key:
            return True, 0.0
        payload = {
            "model": self.settings.opencode_decision_model,
            "state": (
                f"Question: {candidate.question}. YES price={candidate.yes_price}. "
                f"Liquidity={candidate.liquidity}. Spread={candidate.spread}."
            ),
            "questions": {
                "worth_estimating": {
                    "type": "noul",
                    "instructions": (
                        "Is it worth spending a deeper probability estimate on this market "
                        "given liquidity, price band, and potential mispricing?"
                    ),
                }
            },
        }
        resp = self._http().post(
            f"{self.settings.opencode_go_base}/systemone/v1/systemone",
            headers=self._headers(),
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()
        cost = float(data.get("usage", {}).get("cost", 0) or data.get("cost_usd") or 0.01)
        answers = data.get("answers") or data.get("questions") or {}
        worth = answers.get("worth_estimating")
        if isinstance(worth, dict):
            value = worth.get("value", worth.get("answer"))
        else:
            value = worth
        if isinstance(value, bool):
            return value, cost
        if isinstance(value, str):
            return value.strip().lower() in {"yes", "true", "y", "1"}, cost
        # Unknown shape: default to estimating
        return True, cost

    def estimate(self, candidate: Candidate) -> ResearchResult:
        if not self.settings.opencode_api_key:
            return ResearchResult(
                estimate=None,
                triaged_in=True,
                model=self.settings.opencode_chat_model,
                prompt_version=PROMPT_VERSION,
                tokens_in=0,
                tokens_out=0,
                cost_usd=0.0,
                error="missing_opencode_api_key",
            )
        user = ESTIMATE_USER_TEMPLATE.format(
            question=candidate.question,
            venue=candidate.venue,
            market_id=candidate.market_id,
            m=candidate.yes_price,
            liquidity=candidate.liquidity,
            volume_24h=candidate.volume_24h,
            hours_to_end=candidate.hours_to_end,
            category=candidate.category,
        )
        # Prefer OpenAI-compatible chat completions path under Go
        payload: dict[str, Any] = {
            "model": self.settings.opencode_chat_model,
            "messages": [
                {"role": "system", "content": ESTIMATE_SYSTEM},
                {"role": "user", "content": user},
            ],
            "temperature": 0.2,
        }
        resp = self._http().post(
            f"{self.settings.opencode_go_base}/v1/chat/completions",
            headers=self._headers(),
            json=payload,
        )
        # Fallback alternate path used by some Go docs
        if resp.status_code == 404:
            resp = self._http().post(
                f"{self.settings.opencode_go_base}/openai/v1/chat/completions",
                headers=self._headers(),
                json=payload,
            )
        resp.raise_for_status()
        data = resp.json()
        text = ""
        choices = data.get("choices") or []
        if choices:
            message = choices[0].get("message") or {}
            text = str(message.get("content") or "")
        usage = data.get("usage") or {}
        tokens_in = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
        tokens_out = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
        cost = float(data.get("cost_usd") or usage.get("cost") or 0.02)
        estimate = parse_estimate_json(text)
        return ResearchResult(
            estimate=estimate,
            triaged_in=True,
            model=self.settings.opencode_chat_model,
            prompt_version=PROMPT_VERSION,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost,
            raw_text=text,
            error=None if estimate else "invalid_estimate_json",
        )
