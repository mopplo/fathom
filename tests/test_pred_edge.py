from fathom.core.config import Settings
from fathom.exec.strategies.pred_edge import collect_pred_edge_signals


class _FakeConn:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, *_a, **_k):
        class R:
            def __init__(self, rows):
                self._rows = rows

            def fetchall(self):
                return self._rows

        return R(self.rows)


def test_pred_edge_emits_when_threshold_met():
    settings = Settings.model_validate(
        {
            "PRED_EDGE_MIN": 0.08,
            "PRED_EDGE_MIN_HOURS": 24,
            "PRED_EDGE_MAX_NOTIONAL_USD": 25,
            "BANKROLL_USD": 500,
            "MAX_SPREAD": 0.08,
            "MIN_LIQUIDITY": 2000,
        }
    )
    rows = [
        {
            "forecast_id": 1,
            "venue": "polymarket",
            "market_id": "m1",
            "p": 0.7,
            "m": 0.5,
            "liquidity": 5000,
            "spread": 0.02,
            "hours_to_end": 48,
                "question": "Will X?",
                "fee_data": {"feesEnabled": True, "feeSchedule": {"rate": 0.01}},
            }
    ]
    assert collect_pred_edge_signals(
        settings=settings, conn=_FakeConn(rows), open_markets=set()
    ) == []

    good = [
        {"market_id": f"settled-{i}", "brier_ai": 0.1, "brier_market": 0.2,
         "p": 0.8, "m": 0.5, "spread": 0.02, "outcome": "yes"}
        for i in range(100)
    ]

    class _CalibratedConn:
        def execute(self, sql, *_a, **_k):
            data = good if "FROM outcomes" in sql else rows

            class R:
                def fetchall(self_inner):
                    return data

            return R()

    signals = collect_pred_edge_signals(
        settings=settings, conn=_CalibratedConn(), open_markets=set()  # type: ignore[arg-type]
    )
    assert len(signals) == 1
    assert signals[0].side == "buy"
    assert signals[0].symbol_or_market == "m1"


def test_pred_edge_skips_open_and_low_edge():
    settings = Settings.model_validate({"PRED_EDGE_MIN": 0.08, "PRED_EDGE_MIN_HOURS": 24})
    rows = [
        {
            "forecast_id": 1,
            "venue": "polymarket",
            "market_id": "open1",
            "p": 0.9,
            "m": 0.5,
            "liquidity": 5000,
            "spread": 0.02,
            "hours_to_end": 48,
            "question": "q",
        },
        {
            "forecast_id": 2,
            "venue": "polymarket",
            "market_id": "low",
            "p": 0.55,
            "m": 0.5,
            "liquidity": 5000,
            "spread": 0.02,
            "hours_to_end": 48,
            "question": "q2",
        },
    ]
    signals = collect_pred_edge_signals(
        settings=settings, conn=_FakeConn(rows), open_markets={"open1"}
    )
    assert signals == []


def test_pred_edge_blocks_signals_when_ai_brier_worse_than_market():
    settings = Settings.model_validate(
        {
            "PRED_EDGE_MIN": 0.08,
            "PRED_EDGE_MIN_HOURS": 24,
            "PRED_EDGE_MAX_NOTIONAL_USD": 25,
            "BANKROLL_USD": 500,
            "MAX_SPREAD": 0.08,
            "MIN_LIQUIDITY": 2000,
        }
    )
    forecast_rows = [
        {
            "forecast_id": 131,
            "venue": "polymarket",
            "market_id": "m-paul",
            "p": 0.83,
            "m": 0.705,
            "liquidity": 5000,
            "spread": 0.01,
            "hours_to_end": 48,
            "question": "Boxing: Jake Paul vs. Cedric Doumbe",
            "category": "sports",
        }
    ]
    bad_outcomes = [
        {"brier_ai": 0.226, "brier_market": 0.193, "category": "sports"} for _ in range(66)
    ]

    class _ConnWithOutcomes:
        def execute(self, sql: str, *_a, **_k):
            data = bad_outcomes if "FROM outcomes" in sql else forecast_rows

            class R:
                def fetchall(self_inner):
                    return data

            return R()

    signals = collect_pred_edge_signals(
        settings=settings, conn=_ConnWithOutcomes(), open_markets=set()  # type: ignore[arg-type]
    )
    assert signals == []

