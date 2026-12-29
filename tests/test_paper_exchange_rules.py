import time

import pytest

from fathom.core.config import Settings
from fathom.exec.adapters.paper import PaperAdapter
from fathom.exec.types import OrderIntent


def _intent(**kwargs) -> OrderIntent:
    base = dict(
        strategy="crypto_tsmom_daily",
        lane="CRYPTO",
        venue="cex_spot",
        symbol_or_market="BTCUSDT",
        side="buy",
        qty=0.000101,
        limit_price=48_910.0,
        notional_usd=4.94,
        mode="paper",
        client_order_id="c" * 20,
        signal_key="k",
        quote_age_s=0.0,
        meta={
            "quote": {
                "captured_ts": time.time(),
                "source": "test",
                "best_bid": 48_899.0,
                "best_ask": 48_901.0,
            },
            "book": {"bids": [[48_899.0, 1.0]], "asks": [[48_901.0, 1.0]]},
        },
    )
    base.update(kwargs)
    return OrderIntent(**base)  # type: ignore[arg-type]


def test_paper_rejects_order_below_binance_minimum():
    result = PaperAdapter(Settings()).place(_intent())
    assert result.status == "rejected"
    assert result.reject_reason == "below_min_notional"


def test_paper_buy_fee_is_taken_from_the_coin():
    result = PaperAdapter(Settings()).place(
        _intent(qty=0.002, notional_usd=100.0, limit_price=50_000.0)
    )
    assert result.status == "filled"
    assert result.qty == pytest.approx(0.002 * (1 - 0.001), rel=1e-6)
    assert result.fee_usd == pytest.approx(result.price * 0.002 * 0.001, rel=1e-4)
