from __future__ import annotations

import json

import httpx

from fathom.core.config import Settings
from fathom.core.models import Candidate
from fathom.exec.strategies.pred_edge import collect_pred_edge_signals
from fathom.research.client import OpenCodeGoClient
from fathom.research.news import NewsResult
from fathom.research.prompts import (
    BLIND_PROMPT_VERSION,
    ESTIMATE_SYSTEM,
    ESTIMATE_SYSTEM_BLIND,
    PROMPT_VERSION,
    prompt_version_for,
    variant_for_market,
)


def test_variant_assignment_is_stable_and_balanced():
    ids = [f"0x{i:040x}" for i in range(2000)]
    first = [variant_for_market(i) for i in ids]
    assert first == [variant_for_market(i) for i in ids]
    blind = sum(v == "blind" for v in first)
    assert 300 < blind < 500
    assert set(first) == {"informed", "blind"}


def test_prompt_version_mapping_keeps_history_attached_to_informed_arm():
    assert prompt_version_for("informed") == PROMPT_VERSION == "v0.2.0"
    assert prompt_version_for("blind") == BLIND_PROMPT_VERSION == "v0.2.0-blind"


def test_blind_system_prompt_never_mentions_the_market_price():
    assert "market price" in ESTIMATE_SYSTEM
    assert "market" not in ESTIMATE_SYSTEM_BLIND.replace("prediction market", "").lower()


def _client(seen: list[dict]) -> OpenCodeGoClient:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": '{"p": 0.6, "rationale": "r", '
                            '"counterargument": "c", "confidence": 0.5}'
                        }
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            },
        )

    settings = Settings.model_validate(
        {"OPENCODE_API_KEY": "k", "OPENCODE_GO_BASE": "https://openrouter.ai/api/v1"}
    )
    class News:
        def fetch(self, question):
            return NewsResult(headlines=["2026-12-28: Forecast calls for rain"])

        def close(self):
            pass

    return OpenCodeGoClient(
        settings, client=httpx.Client(transport=httpx.MockTransport(handler)), news=News()
    )


def _candidate() -> Candidate:
    return Candidate(
        venue="polymarket",
        market_id="m1",
        question="Will it rain?",
        yes_price=0.4123,
        liquidity=5000,
        volume_24h=2000,
        hours_to_end=48,
        category="other",
        yes_outcome="It rains.",
        resolution_rules="Resolves Yes if rain is recorded.",
        event_title="Weather",
        strategy="polymarket_prob",
        strategy_version="v0.1.0",
    )


def test_estimate_defaults_to_informed_prompt_with_price():
    seen: list[dict] = []
    result = _client(seen).estimate(_candidate())
    assert result.prompt_version == "v0.2.0"
    assert "0.4123" in seen[0]["messages"][1]["content"]


def test_blind_estimate_hides_price_and_tags_version():
    seen: list[dict] = []
    result = _client(seen).estimate(_candidate(), variant="blind")
    assert result.prompt_version == "v0.2.0-blind"
    sent = json.dumps(seen[0]["messages"])
    assert "0.4123" not in sent
    assert "YES price" not in sent
    assert "Will it rain?" in sent


class _RecordingConn:
    def __init__(self):
        self.calls: list[tuple[str, object]] = []

    def execute(self, sql: str, params=None):
        self.calls.append((sql, params))

        class R:
            def fetchall(self_inner):
                return []

        return R()


def test_pred_edge_loads_only_the_active_prompt_version():
    conn = _RecordingConn()
    settings = Settings.model_validate({"PRED_PROMPT_VARIANT": "informed"})
    collect_pred_edge_signals(settings=settings, conn=conn)  # type: ignore[arg-type]
    forecast_sql, forecast_params = next(c for c in conn.calls if "FROM forecasts" in c[0])
    outcome_sql, outcome_params = next(c for c in conn.calls if "FROM outcomes" in c[0])
    assert "prompt_version" in forecast_sql
    assert forecast_params["prompt_version"] == "v0.2.0"  # type: ignore[index]
    assert "prompt_version" in outcome_sql
    assert outcome_params["prompt_version"] == "v0.2.0"  # type: ignore[index]


def test_pred_edge_never_trades_blind_forecasts():
    conn = _RecordingConn()
    settings = Settings.model_validate({"PRED_PROMPT_VARIANT": "blind"})
    assert collect_pred_edge_signals(settings=settings, conn=conn) == []  # type: ignore[arg-type]
    assert conn.calls == []


def test_calibration_model_filter_is_optional():
    conn = _RecordingConn()
    collect_pred_edge_signals(settings=Settings(), conn=conn)  # type: ignore[arg-type]
    _sql, params = next(c for c in conn.calls if "FROM outcomes" in c[0])
    assert params["model"] is None  # type: ignore[index]

    conn = _RecordingConn()
    settings = Settings.model_validate({"PRED_CALIBRATION_MODEL": "kimi-k3"})
    collect_pred_edge_signals(settings=settings, conn=conn)  # type: ignore[arg-type]
    _sql, params = next(c for c in conn.calls if "FROM outcomes" in c[0])
    assert params["model"] == "kimi-k3"  # type: ignore[index]
