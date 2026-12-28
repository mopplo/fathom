from fathom.exec.risk_gate import check
from fathom.exec.types import ExecControls, OrderIntent, PositionView


def _controls(**kwargs) -> ExecControls:
    base = dict(
        strategy="cex_ma_paper",
        lane="CRYPTO",
        mode="paper",
        halted=False,
        halt_reason="",
        daily_loss_limit_usd=5.0,
        max_order_usd=10.0,
        max_open_positions=3,
        bankroll_usd=100.0,
        symbol_whitelist=("BTCUSDT", "ETHUSDT"),
        cooldown_seconds=300,
    )
    base.update(kwargs)
    return ExecControls(**base)  # type: ignore[arg-type]


def _intent(**kwargs) -> OrderIntent:
    base = dict(
        strategy="cex_ma_paper",
        lane="CRYPTO",
        venue="cex_spot",
        symbol_or_market="BTCUSDT",
        side="buy",
        qty=0.001,
        limit_price=50000.0,
        notional_usd=10.0,
        mode="paper",
        client_order_id="abc",
        signal_key="k1",
        quote_age_s=1.0,
        meta={},
    )
    base.update(kwargs)
    return OrderIntent(**base)  # type: ignore[arg-type]


def test_allow_happy_path():
    d = check(_intent(), controls=_controls(), positions=[], today_pnl=0.0)
    assert d.ok


def test_reject_mode_off():
    d = check(_intent(), controls=_controls(mode="off"), positions=[], today_pnl=0)
    assert not d.ok and d.reason == "mode_off"


def test_reject_halted():
    d = check(
        _intent(),
        controls=_controls(halted=True, halt_reason="kill"),
        positions=[],
        today_pnl=0,
    )
    assert not d.ok and d.reason.startswith("halted:")


def _held(qty: float = 0.001) -> list[PositionView]:
    return [PositionView("cex_ma_paper", "BTCUSDT", "paper", "long", qty, 50000.0, 0.0)]


def test_allow_sell_when_halted():
    d = check(
        _intent(side="sell"),
        controls=_controls(halted=True, halt_reason="kill"),
        positions=_held(),
        today_pnl=0,
    )
    assert d.ok


def test_allow_sell_when_daily_loss_hit():
    d = check(
        _intent(side="sell"),
        controls=_controls(),
        positions=_held(),
        today_pnl=-5.0,
    )
    assert d.ok


def test_allow_full_exit_after_position_appreciates_above_order_limit():
    d = check(
        _intent(side="sell", limit_price=60000.0, notional_usd=60.0),
        controls=_controls(),
        positions=_held(),
        today_pnl=0,
    )
    assert d.ok


def test_reject_sell_larger_than_position():
    for positions in ([], _held(0.0005)):
        d = check(
            _intent(side="sell"),
            controls=_controls(),
            positions=positions,
            today_pnl=0,
        )
        assert not d.ok and d.reason == "insufficient_position"


def test_reject_whitelist():
    d = check(
        _intent(symbol_or_market="SOLUSDT"),
        controls=_controls(),
        positions=[],
        today_pnl=0,
    )
    assert not d.ok and d.reason == "symbol_not_whitelisted"


def test_reject_stale_quote():
    d = check(_intent(quote_age_s=31), controls=_controls(), positions=[], today_pnl=0)
    assert not d.ok and d.reason == "stale_quote"


def test_paper_ignores_daily_loss_and_an_existing_loss_halt():
    assert check(_intent(), controls=_controls(), positions=[], today_pnl=-5.0).ok
    halted = check(
        _intent(),
        controls=_controls(halted=True, halt_reason="daily_loss_limit"),
        positions=[],
        today_pnl=-20.0,
    )
    assert halted.ok


def test_live_rejects_daily_loss():
    d = check(
        _intent(mode="live"),
        controls=_controls(mode="live"),
        positions=[],
        today_pnl=-5.0,
    )
    assert not d.ok and d.reason == "daily_loss_limit"


def test_reject_max_order():
    d = check(_intent(notional_usd=11.0), controls=_controls(), positions=[], today_pnl=0)
    assert not d.ok and d.reason == "max_order_usd"


def test_reject_max_open_positions():
    positions = [
        PositionView("cex_ma_paper", "BTCUSDT", "paper", "long", 1.0, 1.0, 0.0),
        PositionView("cex_ma_paper", "ETHUSDT", "paper", "long", 1.0, 1.0, 0.0),
        PositionView("cex_ma_paper", "XRPUSDT", "paper", "long", 1.0, 1.0, 0.0),
    ]
    d = check(
        _intent(symbol_or_market="SOLUSDT"),
        controls=_controls(symbol_whitelist=("BTCUSDT", "ETHUSDT", "XRPUSDT", "SOLUSDT")),
        positions=positions,
        today_pnl=0,
    )
    assert not d.ok and d.reason == "max_open_positions"


def test_reject_cooldown():
    d = check(
        _intent(),
        controls=_controls(cooldown_seconds=300),
        positions=[],
        today_pnl=0,
        last_order_age_s=10,
    )
    assert not d.ok and d.reason == "cooldown"


def test_reject_mode_mismatch():
    d = check(_intent(mode="live"), controls=_controls(mode="paper"), positions=[], today_pnl=0)
    assert not d.ok and d.reason == "mode_mismatch"


def test_reject_event_exposure():
    pos = PositionView("pred_edge_paper", "m-a", "paper", "long", 10.0, 5.0, 0.0)
    d = check(
        _intent(
            lane="PRED",
            strategy="pred_edge_paper",
            venue="polymarket",
            symbol_or_market="m-b",
            qty=2.0,
            limit_price=5.0,
            notional_usd=10.0,
            meta={"event_key": "evt", "event_members": ["m-a", "m-b"]},
        ),
        controls=_controls(lane="PRED", strategy="pred_edge_paper", symbol_whitelist=()),
        positions=[pos],
        today_pnl=0,
        max_event_usd=55,
    )
    assert not d.ok and d.reason == "event_exposure"


def test_reject_invalid_size():
    d = check(_intent(qty=0, notional_usd=0), controls=_controls(), positions=[], today_pnl=0)
    assert not d.ok and d.reason == "invalid_size"
