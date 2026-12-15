from fathom.settle.metrics import brier_score, calibration_bucket, trade_pnl


def test_brier_perfect():
    assert brier_score(1.0, True) == 0.0
    assert brier_score(0.0, False) == 0.0


def test_brier_wrong():
    assert brier_score(1.0, False) == 1.0


def test_calibration_bucket():
    assert calibration_bucket(0.42) == "0.4-0.5"


def test_trade_pnl_yes_win():
    assert trade_pnl("yes", 0.4, 10.0, 0.1, "yes") == 5.9


def test_trade_pnl_yes_lose():
    assert trade_pnl("yes", 0.4, 10.0, 0.1, "no") == -4.1


def test_trade_pnl_no_win():
    assert trade_pnl("no", 0.4, 10.0, 0.1, "no") == 5.9
