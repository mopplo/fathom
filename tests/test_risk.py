from fathom.risk.sizing import evaluate_risk, fractional_kelly


def test_fractional_kelly_positive_edge():
    f = fractional_kelly(0.6, 0.4, 0.25)
    assert f > 0


def test_fractional_kelly_no_edge():
    assert fractional_kelly(0.4, 0.5, 0.25) == 0.0


def test_evaluate_risk_allows_with_edge():
    d = evaluate_risk(
        p=0.6,
        market_price=0.4,
        bankroll_usd=500,
        open_exposure_usd=0,
        kelly_fraction=0.25,
        max_risk_per_trade_pct=0.02,
        max_total_exposure_pct=0.6,
        max_unresolved_exposure_pct=0.5,
    )
    assert d.allow
    assert d.size_usd > 0


def test_evaluate_risk_blocks_exposure():
    d = evaluate_risk(
        p=0.9,
        market_price=0.4,
        bankroll_usd=500,
        open_exposure_usd=500,
        kelly_fraction=0.25,
        max_risk_per_trade_pct=0.02,
        max_total_exposure_pct=0.6,
        max_unresolved_exposure_pct=0.5,
    )
    assert not d.allow
    assert d.reason == "exposure_cap"
