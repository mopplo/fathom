from decimal import Decimal

from fathom.core.config import Settings
from fathom.exec.market_rules import MarketRules
from fathom.exec.quotes import Quote
from fathom.exec.types import OrderResult
from fathom.jobs.testnet_check import refuse_reason, run_checks

BTC = MarketRules(step=Decimal("0.00001"), min_qty=Decimal("0.00001"), min_notional=Decimal("5"))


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


class FakeExchange:
    """In-memory spot account. place() can hide its own response."""

    def __init__(self, *, hide_response: bool = False, fee_btc: float = 0.00001) -> None:
        self.hide_response = hide_response
        self.fee_btc = fee_btc
        self.place_calls = 0
        self.balances = {"BTC": 1.0, "USDT": 10_000.0}
        self.orders: dict[str, OrderResult] = {}
        self.trades: list[dict] = []

    def place(self, intent):
        self.place_calls += 1
        price = 100_000.0 if intent.side == "buy" else 99_900.0
        gross = float(intent.qty)
        notional = gross * price
        if notional + 1e-9 < 5:
            rejected = OrderResult(status="rejected", reject_reason="below_min_notional")
            self.orders[intent.client_order_id] = rejected
            return rejected
        fee = self.fee_btc if intent.side == "buy" else 0.0
        fee_usdt = 0.0 if intent.side == "buy" else notional * 0.001
        if intent.side == "buy":
            self.balances["BTC"] += gross - fee
            self.balances["USDT"] -= notional
        else:
            self.balances["BTC"] -= gross
            self.balances["USDT"] += notional - fee_usdt
        order_id = f"ex-{self.place_calls}"
        fees = {"BTC": fee} if fee else {"USDT": fee_usdt}
        result = OrderResult(
            status="filled",
            price=price,
            qty=gross - fee,
            fee_usd=fee * price if fee else fee_usdt,
            venue_order_id=order_id,
            raw={
                "venue_detail": {
                    "gross_qty": gross,
                    "quote_cost": notional,
                    "fees": fees,
                }
            },
        )
        self.orders[intent.client_order_id] = result
        self.trades.append(
            {
                "id": str(self.place_calls),
                "order": order_id,
                "side": intent.side,
                "amount": gross,
                "price": price,
                "cost": notional,
                "fee": {
                    "currency": "BTC" if intent.side == "buy" else "USDT",
                    "cost": fee or fee_usdt,
                },
            }
        )
        # Drop only the recovery buy, after the minimum-size rejection.
        if self.hide_response and any(
            order.reject_reason == "below_min_notional" for order in self.orders.values()
        ) and intent.side == "buy":
            self.dropped_client_order_id = intent.client_order_id
            self.hide_response = False
            return OrderResult(status="unknown", reject_reason="response_dropped")
        return result

    def query_order(self, symbol, coid, *, side, qty, limit_price):
        return self.orders.get(coid) or OrderResult(status="unknown", reject_reason="missing")

    def fetch_balances(self):
        return dict(self.balances)

    def fetch_trades(self, symbol, since_ms):
        return list(self.trades)

    def close(self):
        return None


def _settings():
    return Settings.model_validate(
        {"BINANCE_TESTNET": True, "BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s"}
    )


def _patch(monkeypatch):
    quote = Quote(
        bids=[[99_900.0, 2.0]],
        asks=[[100_000.0, 2.0]],
        captured_at=0.0,
        source="test",
    )
    monkeypatch.setattr(
        "fathom.jobs.testnet_check.QuoteProvider.fetch",
        lambda self, lane, venue, symbol: quote,
    )
    monkeypatch.setattr("fathom.jobs.testnet_check.rules_for", lambda symbol: BTC)
    monkeypatch.setattr("fathom.jobs.testnet_check.time.time", lambda: 1.0)


def test_lost_response_is_recovered_without_a_second_order(monkeypatch):
    _patch(monkeypatch)
    exchange = FakeExchange(hide_response=True)
    result = run_checks(_settings(), adapter=exchange)
    lost = next(step for step in result["steps"] if "lost_response" in step)
    assert lost["recovered"] == "filled"
    assert lost["same_order"] is True
    assert lost["duplicate_place"] is False
    assert result["ok"] is True


def test_balance_or_fee_mismatch_fails_the_check(monkeypatch):
    _patch(monkeypatch)
    exchange = FakeExchange()
    original = exchange.fetch_balances
    reads = {"n": 0}

    def drifted():
        balances = original()
        reads["n"] += 1
        if reads["n"] > 1:
            balances["USDT"] -= 1.0
        return balances

    exchange.fetch_balances = drifted
    result = run_checks(_settings(), adapter=exchange)
    assert result["ok"] is False
    assert result["reconcile_issues"]
