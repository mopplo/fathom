from datetime import UTC, datetime

import pytest

from fathom.strategy.clock import FixedClock, SystemClock


def test_system_clock_is_utc():
    now = SystemClock().now()
    assert now.tzinfo is not None
    assert now.utcoffset() == UTC.utcoffset(now)


def test_fixed_clock_returns_given_instant():
    instant = datetime(2026, 1, 1, 12, tzinfo=UTC)
    assert FixedClock(instant).now() == instant


def test_fixed_clock_rejects_naive_datetime():
    with pytest.raises(ValueError):
        FixedClock(datetime(2026, 1, 1, 12))
