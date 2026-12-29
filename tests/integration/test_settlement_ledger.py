from fathom.db import repos
from fathom.db.connection import connect


def test_failed_settlement_fill_leaves_the_position_open(test_settings, monkeypatch):
    with connect(test_settings) as conn:
        conn.execute(
            """
            INSERT INTO exec_positions (
              strategy, lane, symbol_or_market, mode, side, qty, avg_price, realized_pnl_usd
            ) VALUES ('pred_edge_paper', 'PRED', 'm-fail', 'paper', 'yes', 10, 0.4, 0)
            """
        )
        conn.commit()

        original = conn.execute

        def execute(sql, params=None):
            if isinstance(sql, str) and "INSERT INTO exec_fills" in sql:
                raise RuntimeError("fill insert failed")
            return original(sql, params)

        monkeypatch.setattr(conn, "execute", execute)
        try:
            repos.settle_pred_exec_positions(conn, market_id="m-fail", outcome_yes=True)
        except RuntimeError:
            conn.rollback()
        monkeypatch.setattr(conn, "execute", original)
        row = conn.execute(
            "SELECT qty, realized_pnl_usd FROM exec_positions WHERE symbol_or_market = 'm-fail'"
        ).fetchone()
        fills = conn.execute(
            "SELECT COUNT(*)::int AS n FROM exec_fills WHERE symbol_or_market = 'm-fail'"
        ).fetchone()
        assert float(row["qty"]) == 10
        assert float(row["realized_pnl_usd"]) == 0
        assert fills["n"] == 0
