from fathom.core.config import Settings
from fathom.jobs.testnet_check import refuse_reason


def test_testnet_check_refuses_when_testnet_is_off():
    settings = Settings.model_validate(
        {"BINANCE_TESTNET": False, "BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s"}
    )
    assert refuse_reason(settings) == "testnet_required"


def test_testnet_check_refuses_without_keys():
    settings = Settings.model_validate(
        {"BINANCE_TESTNET": True, "BINANCE_API_KEY": "", "BINANCE_API_SECRET": ""}
    )
    assert refuse_reason(settings) == "missing_binance_keys"
