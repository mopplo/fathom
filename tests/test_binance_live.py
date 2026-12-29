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
        qty=0.1,
        limit_price=100.0,
        notional_usd=10.0,
        mode="live",
        client_order_id="a" * 40,
        signal_key="k",
        quote_age_s=0.0,
        meta={},
    )
    base.update(kwargs)
    return OrderIntent(**base)  # type: ignore[arg-type]


def test_binance_place_limit():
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
    result = ad.place(_intent(qty=0.1))
    assert result.status == "filled"
    assert result.qty == 0.1 - 0.00001
    assert result.fee_usd == 0.00001 * 100.0


def test_sell_rejected_when_balance_is_insufficient():
    settings = Settings.model_validate(
        {"BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s"}
    )
    ex = _FakeEx(free_btc=0.004)
    ad = BinanceLiveAdapter(settings, exchange=ex)
    result = ad.place(_intent(side="sell", qty=0.1))
    assert result.status == "rejected"
    assert result.reject_reason == "insufficient_balance"
    assert ex.orders == []


def test_live_order_is_bounded_ioc_limit():
    settings = Settings.model_validate(
        {"BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s", "EXEC_LIVE_MAX_ORDER_USD": 10}
    )
    ex = _FakeEx()
    calls = []
    original = ex.create_order

    def capture(*args):
        calls.append(args)
        return original(*args)

    ex.create_order = capture  # type: ignore[method-assign]
    ad = BinanceLiveAdapter(settings, exchange=ex)
    result = ad.place(_intent(qty=0.2, notional_usd=20.0, limit_price=100.5))
    assert result.status == "filled"
    _, kind, _, amount, price, params = calls[0]
    assert kind == "limit"
    assert price == 100.5
    assert params["timeInForce"] == "IOC"
    assert amount * price <= 10.0 + 1e-9


def test_zero_fill_is_not_recorded_as_filled():
    settings = Settings.model_validate({"BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s"})
    ex = _FakeEx()
    ex.create_order = lambda *a: {  # type: ignore[method-assign]
        "id": "1", "status": "expired", "filled": 0, "amount": 0.1
    }
    result = BinanceLiveAdapter(settings, exchange=ex).place(_intent())
    assert result.status == "rejected"
    assert result.reject_reason == "ioc_unfilled"


def test_timeout_queries_client_order_and_recovers_fill():
    settings = Settings.model_validate({"BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s"})
    ex = _FakeEx()
    sent = []
    looked = []

    def timeout(*args):
        sent.append(args)
        raise TimeoutError("timeout")

    def lookup(_id, market, params):
        looked.append(params)
        return {
            "id": "found",
            "clientOrderId": "a" * 36,
            "status": "closed",
            "side": "buy",
            "amount": 0.1,
            "filled": 0.1,
            "average": 100.0,
            "fee": {"cost": 0.001, "currency": "USDT"},
        }

    ex.create_order = timeout  # type: ignore[method-assign]
    ex.fetch_order = lookup  # type: ignore[attr-defined]
    result = BinanceLiveAdapter(settings, exchange=ex).place(_intent())
    assert result.status == "filled"
    assert result.venue_order_id == "found"
    assert looked == [{"origClientOrderId": "a" * 36}]
    assert len(sent) == 1


def test_timeout_without_confirmation_remains_unknown():
    settings = Settings.model_validate({"BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s"})
    ex = _FakeEx()

    def timeout(*args):
        raise TimeoutError("timeout")

    ex.create_order = timeout  # type: ignore[method-assign]
    ex.fetch_order = timeout  # type: ignore[attr-defined]
    result = BinanceLiveAdapter(settings, exchange=ex).place(_intent())
    assert result.status == "unknown"


def test_live_rejects_order_below_minimum_notional():
    settings = Settings.model_validate(
        {"BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s", "BINANCE_TESTNET": True}
    )
    ex = _FakeEx()
    result = BinanceLiveAdapter(settings, exchange=ex).place(
        _intent(qty=0.000101, limit_price=48_910.0, notional_usd=4.94)
    )
    assert result.status == "rejected"
    assert result.reject_reason == "below_min_notional"
    assert ex.orders == []


def test_qty_below_precision_rejected():
    settings = Settings.model_validate(
        {"BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s"}
    )
    ex = _FakeEx(free_btc=1.0)

    def zero_precision(_market, _amount):
        return "0"

    ex.amount_to_precision = zero_precision  # type: ignore[method-assign]
    ad = BinanceLiveAdapter(settings, exchange=ex)
    result = ad.place(_intent(side="sell", qty=0.1))
    assert result.status == "rejected"
    assert result.reject_reason == "qty_below_precision"
