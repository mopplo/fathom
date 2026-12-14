from fathom.core.config import Settings
from fathom.exec.adapters.binance_live import BinanceLiveAdapter
from fathom.exec.types import OrderIntent


class _FakeEx:
    def __init__(self):
        self.orders = []
        self.cancelled = []

    def create_order(self, market, type_, side, amount, price, params):
        self.orders.append((market, type_, side, amount, params))
        return {
            "id": "oid-1",
            "filled": amount,
            "average": 100.0,
            "fee": {"cost": 0.01},
        }

    def fetch_open_orders(self, market=None):
        return [{"id": "oid-2", "symbol": market or "BTC/USDT"}]

    def cancel_order(self, oid, symbol):
        self.cancelled.append((oid, symbol))

    def fetch_balance(self):
        return {"total": {"USDT": 50.0}}


def _intent() -> OrderIntent:
    return OrderIntent(
        strategy="cex_ma_paper",
        lane="CRYPTO",
        venue="cex_spot",
        symbol_or_market="BTCUSDT",
        side="buy",
        qty=0.01,
        limit_price=100.0,
        notional_usd=1.0,
        mode="live",
        client_order_id="a" * 40,
        signal_key="k",
        quote_age_s=0.0,
        meta={},
    )


def test_binance_place_market():
    settings = Settings.model_validate(
        {"BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s", "BINANCE_TESTNET": True}
    )
    ex = _FakeEx()
    ad = BinanceLiveAdapter(settings, exchange=ex)
    result = ad.place(_intent())
    assert result.status == "filled"
    assert result.price == 100.0
    assert ex.orders[0][0] == "BTC/USDT"


def test_binance_missing_keys():
    settings = Settings.model_validate({"BINANCE_API_KEY": "", "BINANCE_API_SECRET": ""})
    ad = BinanceLiveAdapter(settings, exchange=_FakeEx())
    result = ad.place(_intent())
    assert result.status == "rejected"
    assert result.reject_reason == "missing_binance_keys"


def test_cancel_all():
    settings = Settings.model_validate(
        {"BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s"}
    )
    ex = _FakeEx()
    ad = BinanceLiveAdapter(settings, exchange=ex)
    n = ad.cancel_all("BTCUSDT")
    assert n == 1
    assert ex.cancelled
