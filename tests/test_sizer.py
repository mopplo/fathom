from datetime import UTC, datetime

from fathom.exec.strategies.pred_edge import PredEdgeStrategy
from fathom.portfolio.sizer import SizerConfig, size_probability, size_target_weight
from fathom.strategy.context import DictFeatures, StrategyContext
from fathom.strategy.marketdata import MemoryMarketData
from fathom.strategy.view import View


def _prob(**meta) -> View:
    base = {"m": 0.5, "spread": 0.02, "liquidity": 5000, "hours_to_end": 48, "market_id": "m1"}
    base.update(meta)
    return View(
        instrument="polymarket:m1",
        kind="probability",
        value=0.7,
        event_key="evt",
        meta=base,
    )


def _config(**kwargs) -> SizerConfig:
    base = dict(
        kelly_fraction=0.25,
        bankroll_usd=500,
        max_risk_per_trade_pct=0.02,
        max_total_exposure_pct=0.6,
        max_unresolved_exposure_pct=0.5,
        max_notional_usd=25,
        min_edge=0.08,
        max_spread=0.08,
        min_liquidity=2000,
        min_hours=24,
    )
    base.update(kwargs)
    return SizerConfig(**base)


def test_half_spread_can_erase_a_thin_edge():
    # Raw edge is 0.10, but half of an 8c spread leaves 0.06, under the 0.08 minimum.
    view = _prob(m=0.50, spread=0.08)
    view = View(
        instrument=view.instrument,
        kind="probability",
        value=0.60,
        event_key="evt",
        meta=view.meta,
    )
    decision = size_probability(view, config=_config(), open_exposure_usd=0)
    assert not decision.allow
    assert decision.reason == "no_edge_after_cost"


def test_probability_size_matches_for_the_same_view():
    view = _prob()
    config = _config()
    first = size_probability(view, config=config, open_exposure_usd=12)
    second = size_probability(view, config=config, open_exposure_usd=12)
    assert first.allow and first.size_usd == second.size_usd
    assert first.size_usd <= 25


def test_event_exposure_caps_notional():
    decision = size_probability(
        _prob(),
        config=_config(
            max_notional_usd=100,
            max_risk_per_trade_pct=1.0,
            max_unresolved_exposure_pct=0.1,
        ),
        open_exposure_usd=0,
        event_exposure_usd=45,
    )
    # bankroll 500 * 0.1 = 50 event room, 5 left after 45 already on the event
    assert decision.allow
    assert decision.size_usd == 5


def test_vol_target_scales_weight():
    view = View(instrument="binance:BTCUSDT", kind="target_weight", value=1.0, event_key="BTCUSDT")
    target = size_target_weight(
        view, price=100.0, volatility=0.2, sleeve_usd=100.0, vol_target=0.1
    )
    assert target.reason == "vol_target"
    assert target.notional_usd == 50
    assert target.qty == 0.5


def _proven_profile():
    from fathom.research.calibration import CalibrationProfile, CalibrationSummary

    return CalibrationProfile(
        overall=CalibrationSummary(
            n=100,
            mean_brier_ai=0.1,
            mean_brier_market=0.2,
            skill=0.5,
            weight=1.0,
            status="calibrated",
        ),
        by_category={},
    )


def test_pred_strategy_emits_probability_without_sizing():
    ctx = StrategyContext(
        now=datetime(2026, 1, 1, tzinfo=UTC),
        data=MemoryMarketData(),
        positions={},
        features=DictFeatures(
            {
                "pred_forecasts": [
                    {
                        "forecast_id": 3,
                        "venue": "polymarket",
                        "market_id": "m9",
                        "p": 0.62,
                        "m": 0.4,
                        "liquidity": 9000,
                        "spread": 0.01,
                        "hours_to_end": 72,
                        "question": "Q",
                            "event_key": "election",
                        }
                    ],
                    "pred_calibration": _proven_profile(),
                }
            ),
    )
    views = PredEdgeStrategy().on_tick(ctx)
    assert len(views) == 1
    assert views[0].kind == "probability"
    assert views[0].value == 0.62
    assert views[0].event_key == "election"
    assert "qty" not in views[0].meta
