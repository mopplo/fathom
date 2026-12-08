import os

from fathom.core.config import Settings


def test_empty_env_numeric_uses_defaults(monkeypatch):
    monkeypatch.setenv("BANKROLL_USD", "")
    monkeypatch.setenv("LLM_DAILY_BUDGET_USD", "")
    # Avoid cached settings from other tests
    from fathom.core import config as config_mod

    config_mod.get_settings.cache_clear()
    s = Settings()
    assert s.bankroll_usd == 500.0
    assert s.llm_daily_budget_usd == 2.0
    config_mod.get_settings.cache_clear()
    # cleanup for other tests
    os.environ.pop("BANKROLL_USD", None)
    os.environ.pop("LLM_DAILY_BUDGET_USD", None)
