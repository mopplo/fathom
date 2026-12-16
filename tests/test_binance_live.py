from fathom.core.config import Settings
from fathom.exec.adapters.binance_live import BinanceLiveAdapter, _net_fill
from fathom.exec.types import OrderIntent


class _FakeEx:
    def __init__(self, *, free_btc: float = 1.0, fee: dict | None = None):
        self.orders = []
        self.cancelled = []
        self._free_btc = free_btc
        self._fee = fee or {"cost": 0.01, "currency": "USDT"}
        self.markets_loaded = False

    def load_markets(self):
        self.markets_loaded = True
        return {}

    def amount_to_precision(self, _market, amount):
        # Truncate to 6 decimal places
        return f"{float(amount):.6f}"

    def create_order(self, market, type_, side, amount, price, params):
        self.orders.append((market, type_, side, float(amount), params))
        return {
            "id": "oid-1",
            "filled": float(amount),
            "average": 100.0,
            "fee": self._fee,
        }

    def fetch_open_orders(self, market=None):
        return [{"id": "oid-2", "symbol": market or "BTC/USDT"}]

    def cancel_order(self, oid, symbol):
        self.cancelled.append((oid, symbol))

    def fetch_balance(self):
        return {
            "total": {"USDT": 50.0, "BTC": self._free_btc},
            "free": {"USDT": 50.0, "BTC": self._free_btc},
        }


def _intent(**kwargs) -> OrderIntent:
    base = dict(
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
    base.update(kwargs)
    return OrderIntent(**base)  # type: ignore[arg-type]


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
    assert ex.markets_loaded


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


def test_net_fill_base_fee_reduces_qty():
    net, fee_usd = _net_fill(
        0.01, 100.0, [{"cost": 0.00001, "currency": "BTC"}], "BTC", "USDT"
    )
    assert net == 0.01 - 0.00001
    assert fee_usd == 0.00001 * 100.0


def test_buy_base_fee_net_qty():
    settings = Settings.model_validate(
        {"BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s"}
    )
    ex = _FakeEx(fee={"cost": 0.00001, "currency": "BTC"})
    ad = BinanceLiveAdapter(settings, exchange=ex)
    result = ad.place(_intent(qty=0.01))
    assert result.status == "filled"
    assert result.qty == 0.01 - 0.00001
    assert result.fee_usd == 0.00001 * 100.0


def test_sell_clamped_to_free_balance():
    settings = Settings.model_validate(
        {"BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s"}
    )
    ex = _FakeEx(free_btc=0.004)
    ad = BinanceLiveAdapter(settings, exchange=ex)
    result = ad.place(_intent(side="sell", qty=0.01))
    assert result.status == "filled"
    assert ex.orders[0][3] == 0.004


def test_qty_below_precision_rejected():
    settings = Settings.model_validate(
        {"BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s"}
    )
    ex = _FakeEx(free_btc=0.0)

    def zero_precision(_market, _amount):
        return "0"

    ex.amount_to_precision = zero_precision  # type: ignore[method-assign]
    ad = BinanceLiveAdapter(settings, exchange=ex)
    result = ad.place(_intent(side="sell", qty=0.01))
    assert result.status == "rejected"
    assert result.reject_reason == "qty_below_precision"
