from fathom.strategy.registry import find_spec, params_version, promotion_ok


def test_version_changes_when_params_change():
    assert params_version({"fast": 20}) != params_version({"fast": 21})
    assert params_version({"b": 1, "a": 2}) == params_version({"a": 2, "b": 1})


def test_shipped_specs_resolve_aliases():
    spec = find_spec("cex_ma_paper")
    assert spec is not None
    assert spec.lane == "CRYPTO"
    assert spec.version == params_version({"fast": 20, "slow": 50, "interval": "1h"})
    assert find_spec("pred_edge").control == "pred_edge_paper"  # type: ignore[union-attr]


def test_promotion_edge():
    spec = find_spec("pred_edge")
    assert spec is not None
    ok, reason = promotion_ok(
        {"trades": 200, "max_drawdown": 0.01, "edge_after_cost": 0.001},
        spec.promotion,
    )
    assert not ok
    assert reason == "edge_after_cost"
