from fathom.settle.metrics import brier_score, calibration_bucket


def test_brier_perfect():
    assert brier_score(1.0, True) == 0.0
    assert brier_score(0.0, False) == 0.0


def test_brier_wrong():
    assert brier_score(1.0, False) == 1.0


def test_calibration_bucket():
    assert calibration_bucket(0.42) == "0.4-0.5"
