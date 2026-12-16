from fathom.core.config import Settings
from fathom.exec.live_gate import check_live_gate


def test_live_gate_requires_env_flag():
    settings = Settings.model_validate({"EXEC_LIVE_ENABLED": False})
    result = check_live_gate(None, strategy="cex_ma", settings=settings, db_mode="live")  # type: ignore[arg-type]
    assert not result.allow
    assert result.reason == "exec_live_enabled_false"


def test_live_gate_requires_db_mode():
    settings = Settings.model_validate({"EXEC_LIVE_ENABLED": True})
    result = check_live_gate(None, strategy="cex_ma", settings=settings, db_mode="paper")  # type: ignore[arg-type]
    assert not result.allow
    assert result.reason == "db_mode_not_live"


def test_live_gate_reads_report_samples():
    settings = Settings.model_validate({"EXEC_LIVE_ENABLED": True})
    result = check_live_gate(
        None,  # type: ignore[arg-type]
        strategy="cex_ma_paper",
        settings=settings,
        db_mode="live",
        report={"trades": 1, "max_drawdown": 0.01, "edge_after_cost": 0.1},
    )
    assert not result.allow
    assert result.reason.startswith("insufficient_samples")


def test_live_gate_allows_a_report_that_meets_promotion():
    settings = Settings.model_validate({"EXEC_LIVE_ENABLED": True})
    result = check_live_gate(
        None,  # type: ignore[arg-type]
        strategy="cex_ma",
        settings=settings,
        db_mode="live",
        report={"trades": 30, "max_drawdown": 0.1, "edge_after_cost": 0.01},
    )
    assert result.allow
    assert result.reason == "ok"


def test_live_gate_blocks_drawdown():
    settings = Settings.model_validate({"EXEC_LIVE_ENABLED": True})
    result = check_live_gate(
        None,  # type: ignore[arg-type]
        strategy="pred_edge",
        settings=settings,
        db_mode="live",
        report={"trades": 120, "max_drawdown": 0.2, "edge_after_cost": 0.05},
    )
    assert not result.allow
    assert result.reason == "max_drawdown"
