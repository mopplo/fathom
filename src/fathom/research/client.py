from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import httpx

from fathom.core.config import Settings, get_settings
from fathom.core.models import Candidate, ForecastEstimate
from fathom.research.estimate import parse_estimate_json
from fathom.research.news import GdeltNews, NewsResult
from fathom.research.prompts import (
    ESTIMATE_SYSTEM,
    ESTIMATE_SYSTEM_BLIND,
    ESTIMATE_USER_TEMPLATE,
    ESTIMATE_USER_TEMPLATE_BLIND,
    prompt_version_for,
    render_context,
)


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
    news_status: str | None = None
    news_count: int = 0


def chat_completions_url(base: str) -> str:
    """Build chat completions URL for OpenCode Go or OpenAI-compatible hosts."""
    root = base.rstrip("/")
    if root.endswith("/v1") or "openrouter.ai" in root:
        return f"{root}/chat/completions"
    return f"{root}/v1/chat/completions"


def is_openrouter_base(base: str) -> bool:
    return "openrouter.ai" in base.lower()


class OpenCodeGoClient:
    """LLM research client.

    Works with OpenCode Go (default) or OpenAI-compatible providers such as
    OpenRouter by setting OPENCODE_GO_BASE + OPENCODE_CHAT_MODEL.
    """

    def __init__(
        self,
        settings: Settings | None = None,
        client: httpx.Client | None = None,
        *,
        session_id: str | None = None,
        news: GdeltNews | None = None,
    ) -> None:
        self._news = news
        self.settings = settings or get_settings()
        self._client = client
        self._owns_client = client is None
        self.session_id = session_id or f"fathom-{uuid.uuid4()}"

    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=60.0)
        return self._client

    def close(self) -> None:
        if self._news is not None:
            self._news.close()
        if self._owns_client and self._client is not None:
            self._client.close()
            self._client = None

    def _headers(self) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.settings.opencode_api_key}",
            "Content-Type": "application/json",
            "User-Agent": self.settings.llm_user_agent,
        }
        if is_openrouter_base(self.settings.opencode_go_base):
            # OpenRouter optional ranking headers
            if self.settings.llm_http_referer:
                headers["HTTP-Referer"] = self.settings.llm_http_referer
            if self.settings.llm_app_title:
                headers["X-Title"] = self.settings.llm_app_title
        else:
            headers["x-opencode-session"] = self.session_id
        return headers

    def _skip_triage(self) -> bool:
        return bool(self.settings.llm_skip_triage) or is_openrouter_base(
            self.settings.opencode_go_base
        )

    def triage_worth_estimating(self, candidate: Candidate) -> tuple[bool, float]:
        """Return (worth_it, cost_usd).

        OpenRouter / LLM_SKIP_TRIAGE: always estimate (no OpenCode systemone).
        """
        if not self.settings.opencode_api_key:
            return True, 0.0
        if self._skip_triage():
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
            f"{self.settings.opencode_go_base.rstrip('/')}/systemone/v1/systemone",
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

    def estimate(self, candidate: Candidate, variant: str = "informed") -> ResearchResult:
        prompt_version = prompt_version_for(variant)
        if not self.settings.opencode_api_key:
            return ResearchResult(
                estimate=None,
                triaged_in=True,
                model=self.settings.opencode_chat_model,
                prompt_version=prompt_version,
                tokens_in=0,
                tokens_out=0,
                cost_usd=0.0,
                error="missing_opencode_api_key",
            )
        if not candidate.yes_outcome:
            return ResearchResult(
                estimate=None,
                triaged_in=True,
                model=self.settings.opencode_chat_model,
                prompt_version=prompt_version,
                tokens_in=0,
                tokens_out=0,
                cost_usd=0.0,
                error="unknown_yes_outcome",
            )
        if self._news is None:
            self._news = GdeltNews()
        try:
            news = self._news.fetch(candidate.question)
        except Exception:
            news = NewsResult(status="error")
        context = render_context(candidate, news.headlines, news.status)
        if variant == "blind":
            system = ESTIMATE_SYSTEM_BLIND
            user = ESTIMATE_USER_TEMPLATE_BLIND.format(
                context=context,
                question=candidate.question,
                hours_to_end=candidate.hours_to_end,
                category=candidate.category,
            )
        else:
            system = ESTIMATE_SYSTEM
            user = ESTIMATE_USER_TEMPLATE.format(
                context=context,
                question=candidate.question,
                venue=candidate.venue,
                market_id=candidate.market_id,
                m=candidate.yes_price,
                liquidity=candidate.liquidity,
                volume_24h=candidate.volume_24h,
                hours_to_end=candidate.hours_to_end,
                category=candidate.category,
            )
        payload: dict[str, Any] = {
            "model": self.settings.opencode_chat_model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.2,
        }
        url = chat_completions_url(self.settings.opencode_go_base)
        resp = self._http().post(url, headers=self._headers(), json=payload)
        # OpenCode alternate path
        if resp.status_code == 404 and not is_openrouter_base(self.settings.opencode_go_base):
            resp = self._http().post(
                f"{self.settings.opencode_go_base.rstrip('/')}/openai/v1/chat/completions",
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
        cost = float(data.get("cost_usd") or usage.get("cost") or 0.0)
        if cost <= 0 and is_openrouter_base(self.settings.opencode_go_base):
            # Free-tier placeholder so budget accounting still ticks lightly
            cost = 0.0
        estimate = parse_estimate_json(text)
        returned_model = str(data.get("model") or "").strip()
        configured = self.settings.opencode_chat_model
        error = None if estimate else "invalid_estimate_json"
        if is_openrouter_base(self.settings.opencode_go_base):
            if configured in {"openrouter/free", "openrouter/auto"} or configured.startswith("~"):
                estimate = None
                error = "model_not_fixed"
            elif returned_model != configured:
                estimate = None
                error = f"model_mismatch:{returned_model or 'missing'}"
        if not news.headlines:
            prompt_version = f"{prompt_version}-nonews"
        return ResearchResult(
            estimate=estimate,
            triaged_in=True,
            model=returned_model or configured,
            prompt_version=prompt_version,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost,
            raw_text=text,
            error=error,
            news_status=news.status,
            news_count=len(news.headlines),
        )
