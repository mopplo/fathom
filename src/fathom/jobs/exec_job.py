from __future__ import annotations

import argparse
import logging
import sys
import threading
import time
from datetime import UTC, datetime

from fathom.core.config import get_settings
from fathom.db import repos
from fathom.db.connection import connection
from fathom.exec.adapters.binance_live import BinanceLiveAdapter
from fathom.exec.engine import ExecutionEngine
from fathom.exec.live_gate import check_live_gate, publish_live_readiness
from fathom.exec.paper_reset import ensure_paper_epoch
from fathom.exec.quotes import QuoteError
from fathom.exec.reconcile import reconcile_live_crypto
from fathom.exec.safety import check_cumulative_loss
from fathom.exec.strategies import strategy_control_name
from fathom.jobs.chain_scan import run_chain_scan
from fathom.jobs.watchdog import WatchdogState, maybe_run_watchdog
from fathom.ledger.equity import maybe_auto_resume_daily_halt
from fathom.ledger.mark import mark_open_positions
from fathom.notify.telegram import TelegramNotifier
from fathom.runner.daily import DAILY_RETRY, DAILY_STRATEGIES, begin_daily, finish_daily
from fathom.runner.locks import try_strategy_lock, unlock_strategy
from fathom.runner.scheduler import due_strategies
from fathom.strategy.registry import find_spec, lane_for

logger = logging.getLogger("fathom.exec_job")


def _parse_strategies(raw: str) -> list[str]:
    return [s.strip() for s in raw.split(",") if s.strip()]


def run_once(
    *,
    strategies: list[str],
    mode: str,
    live: bool,
    retry_out: set[str] | None = None,
) -> int:
    settings = get_settings()
    detail: dict = {"strategies": {}, "mode": "live" if live else mode}
    live_adapter: BinanceLiveAdapter | None = None

    try:
        with connection(settings) as conn:
            job_name = "exec_live" if live else "exec_paper"
            job_id = repos.start_job_run(conn, job_name)
            conn.commit()
            try:
                if live:
                    live_adapter = BinanceLiveAdapter(settings)
                engine = ExecutionEngine(conn, settings, live=live_adapter)
                force_mode = "live" if live else ("paper" if mode == "paper" else None)

                for alias in strategies:
                    control = strategy_control_name(alias)
                    if not try_strategy_lock(conn, control):
                        detail["strategies"][alias] = {"skipped": "locked"}
                        continue
                    try:
                        ctrl = repos.get_exec_controls(conn, control)
                        if ctrl is None:
                            lane = lane_for(control)
                            if control == "crypto_tsmom_daily":
                                repos.upsert_exec_controls(
                                    conn,
                                    strategy=control,
                                    lane=lane,
                                    mode="paper",
                                    max_order_usd=settings.exec_live_max_order_usd,
                                    bankroll_usd=200.0,
                                    daily_loss_limit_usd=20.0,
                                    symbol_whitelist=",".join(settings.paper_symbol_list),
                                )
                            else:
                                repos.upsert_exec_controls(conn, strategy=control, lane=lane)
                            ctrl = repos.get_exec_controls(conn, control)
                        assert ctrl is not None
                        if maybe_auto_resume_daily_halt(conn, repos, ctrl, now=datetime.now(UTC)):
                            conn.commit()
                            ctrl = repos.get_exec_controls(conn, control) or ctrl

                        if live:
                            if live_adapter is not None and ctrl.get("lane") == "CRYPTO":
                                rec = reconcile_live_crypto(
                                    conn, strategy=control, adapter=live_adapter
                                )
                                if not rec.ok:
                                    detail["strategies"][alias] = {
                                        "error": f"reconcile:{rec.reason}",
                                        "retry": rec.reason
                                        in {"unresolved_live_order", "fetch_failed"},
                                    }
                                    continue
                                try:
                                    check_cumulative_loss(
                                        conn, settings, repos, control, quotes=engine.quotes
                                    )
                                except QuoteError as exc:
                                    detail["strategies"][alias] = {
                                        "error": f"live_mark:{exc.reason}",
                                        "retry": True,
                                    }
                                    continue
                                ctrl = repos.get_exec_controls(conn, control) or ctrl
                            gate = check_live_gate(
                                conn,
                                strategy=control,
                                settings=settings,
                                db_mode=str(ctrl["mode"]),
                            )
                            if (
                                not gate.allow
                                and control == "crypto_tsmom_daily"
                                and settings.exec_live_enabled
                                and str(ctrl["mode"]) == "live"
                                and any(
                                    float(p["qty"]) > 0
                                    for p in repos.list_exec_positions(
                                        conn, strategy=control, mode="live"
                                    )
                                )
                            ):
                                # The engine still blocks every new buy individually.
                                gate = check_live_gate(
                                    conn,
                                    strategy=control,
                                    settings=settings,
                                    db_mode=str(ctrl["mode"]),
                                    side="sell",
                                )
                            if not gate.allow:
                                logger.error("live gate blocked %s: %s", control, gate.reason)
                                detail["strategies"][alias] = {"error": f"live_gate:{gate.reason}"}
                                continue
                            if ctrl["halted"]:
                                if live_adapter is not None:
                                    live_adapter.cancel_all()
                                # Continue into run_strategy: RiskGate is reduce-only
                                # (buys blocked, sells allowed to flatten).

                        daily = control in DAILY_STRATEGIES
                        if daily and not live and ctrl["mode"] != "off":
                            reset = ensure_paper_epoch(engine, control)
                            if not reset["ok"]:
                                detail["strategies"][alias] = {
                                    "error": f"paper_reset:{reset['reason']}",
                                    "retry": True,
                                }
                                continue
                            if reset.get("deferred"):
                                detail["strategies"][alias] = {"skipped": "epoch_wait"}
                                continue
                        daily_now = datetime.now(UTC)
                        daily_mode = "live" if live else "paper"
                        if daily and not begin_daily(conn, control, daily_mode, daily_now):
                            row = conn.execute(
                                """
                                SELECT status FROM exec_daily_runs
                                WHERE strategy=%s AND mode=%s AND day=%s
                                """,
                                (control, daily_mode, daily_now.date()),
                            ).fetchone()
                            pending = not row or row["status"] != "ok"
                            detail["strategies"][alias] = {
                                "skipped": "daily_already_run" if not pending else "daily_wait",
                                "retry": pending,
                            }
                            continue
                        result = engine.run_strategy(
                            alias,
                            force_mode=force_mode,  # type: ignore[arg-type]
                        )
                        if (
                            live
                            and live_adapter is not None
                            and ctrl.get("lane") == "CRYPTO"
                            and (result.get("fills") or result.get("signals"))
                        ):
                            rec = reconcile_live_crypto(
                                conn, strategy=control, adapter=live_adapter
                            )
                            if not rec.ok:
                                result = {**result, "reconcile_error": rec.reason}
                                if rec.reason == "unresolved_live_order":
                                    result["retry"] = True
                        if daily:
                            finish_daily(conn, control, daily_mode, daily_now, result)
                        if live and ctrl["halted"]:
                            result = {**result, "halted_reduce_only": True}
                        detail["strategies"][alias] = result
                    finally:
                        unlock_strategy(conn, control)

                try:
                    detail["marks"] = mark_open_positions(conn, settings, repos)
                except Exception:
                    logger.exception("equity mark failed (isolated)")
                    detail["marks"] = {"error": "mark_failed"}

                try:
                    gate_result = publish_live_readiness(
                        conn, strategy="crypto_tsmom_daily", settings=settings
                    )
                    detail["live_readiness"] = {
                        "ready": gate_result["ready"],
                        "reason": gate_result["reason"],
                    }
                except Exception:
                    logger.exception("could not publish live readiness")
                    conn.rollback()

                repos.finish_job_run(conn, job_id, status="ok", detail=detail)
                conn.commit()
                if retry_out is not None:
                    for alias, item in detail["strategies"].items():
                        if isinstance(item, dict) and (
                            item.get("retry") or item.get("skipped") == "locked"
                        ):
                            retry_out.add(alias)
                logger.info("exec done: %s", detail)
                return 0
            except Exception as exc:
                logger.exception("exec failed")
                try:
                    conn.rollback()
                    repos.finish_job_run(
                        conn, job_id, status="error", detail=detail, error=str(exc)
                    )
                    conn.commit()
                except Exception:
                    logger.exception("failed to record job error after rollback")
                return 1
    finally:
        if live_adapter is not None:
            live_adapter.close()


def monitor_live(strategies: list[str]) -> None:
    """Check live account safety between daily strategy decisions."""
    from fathom.exec.quotes import QuoteProvider

    settings = get_settings()
    if not settings.exec_live_enabled:
        return
    adapter = BinanceLiveAdapter(settings)
    try:
        with connection(settings) as conn:
            for alias in strategies:
                control = strategy_control_name(alias)
                if not try_strategy_lock(conn, control):
                    continue
                try:
                    ctrl = repos.get_exec_controls(conn, control)
                    if not ctrl or ctrl.get("lane") != "CRYPTO":
                        continue
                    has_live = conn.execute(
                        """
                        SELECT 1 FROM exec_orders
                        WHERE strategy = %s AND mode = 'live'
                        LIMIT 1
                        """,
                        (control,),
                    ).fetchone()
                    if ctrl.get("mode") != "live" and not has_live:
                        continue
                    rec = reconcile_live_crypto(conn, strategy=control, adapter=adapter)
                    if not rec.ok:
                        logger.error("live monitor %s: %s", control, rec.reason)
                    check_cumulative_loss(
                        conn, settings, repos, control, quotes=QuoteProvider(settings)
                    )
                    conn.commit()
                finally:
                    unlock_strategy(conn, control)
    except Exception:
        logger.exception("live monitoring failed")
    finally:
        adapter.close()


def maybe_run_chain_scan(last_chain_at: float) -> float:
    """Run chain scan if interval elapsed. Failures are isolated from paper exec."""
    settings = get_settings()
    now = time.time()
    if now - last_chain_at < max(60, settings.chain_scan_seconds):
        return last_chain_at
    try:
        with connection(settings) as conn:
            job_id = repos.start_job_run(conn, "chain_scan")
            conn.commit()
            try:
                detail = run_chain_scan(conn, settings)
                repos.finish_job_run(conn, job_id, status="ok", detail=detail)
                conn.commit()
                logger.info("chain_scan done: %s", detail)
            except Exception as exc:
                logger.exception("chain_scan failed (isolated)")
                try:
                    conn.rollback()
                    repos.finish_job_run(conn, job_id, status="error", detail={}, error=str(exc))
                    conn.commit()
                except Exception:
                    logger.exception("failed to record chain_scan error")
    except Exception:
        logger.exception("chain_scan connection failed (isolated)")
    return now


class PeriodicRunner:
    """Run scan and history collection in the background, without delaying execution ticks."""

    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._warned_missing_key = False
        self._recategorized = False

    def _work(self) -> None:
        from fathom.jobs.periodic import (
            run_arb_census,
            run_history,
            run_periodic,
            run_scan,
            run_settle,
        )

        settings = get_settings()
        if not self._recategorized:
            try:
                from fathom.jobs.recategorize import recategorize

                with connection(settings) as conn:
                    changed, total = recategorize(conn)
                    conn.commit()
                self._recategorized = True
                logger.info("recategorized %s of %s markets", changed, total)
            except Exception:
                logger.exception("category backfill failed (isolated)")
                self._recategorized = True
        jobs = [("history", run_history), ("settle", run_settle), ("arb_census", run_arb_census)]
        if settings.opencode_api_key:
            jobs.append(("scan", run_scan))
        elif not self._warned_missing_key:
            logger.warning(
                "OPENCODE_API_KEY is not set on this runner; leaving scan to GitHub Actions"
            )
            self._warned_missing_key = True
        for name, fn in jobs:
            try:
                run_periodic(name, fn, settings=settings)
            except Exception:
                logger.exception("periodic %s failed (isolated)", name)

    def tick(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._work, name="fathom-periodic", daemon=True)
        self._thread.start()


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="fathom-exec")
    parser.add_argument(
        "--mode",
        choices=["paper", "off"],
        default="paper",
        help="Forced mode for non-live runs (default paper)",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Run in live mode (requires EXEC_LIVE_ENABLED + DB mode=live + paper gate)",
    )
    parser.add_argument(
        "--strategies",
        default="cex_ma,pred_edge",
        help="Comma-separated strategy aliases",
    )
    parser.add_argument(
        "--loop",
        action="store_true",
        help="Loop forever (live runner); uses EXEC_LIVE_TICK_SECONDS",
    )
    parser.add_argument(
        "--with-chain",
        action="store_true",
        default=True,
        help="In --loop mode, also run chain_scan on CHAIN_SCAN_SECONDS (default on)",
    )
    parser.add_argument(
        "--no-chain",
        action="store_true",
        help="Disable chain scan in loop",
    )
    parser.add_argument(
        "--no-periodic",
        action="store_true",
        help="Disable scheduled scan and history collection in loop",
    )
    args = parser.parse_args(argv)
    strategies = _parse_strategies(args.strategies)
    settings = get_settings()
    with_chain = bool(args.with_chain) and not args.no_chain

    if args.live and not settings.exec_live_enabled:
        logger.error("EXEC_LIVE_ENABLED is not set; refusing to start live runner")
        sys.exit(2)

    if args.loop:
        last_chain = 0.0
        last_run: dict[str, datetime] = {}
        retry_at: dict[str, datetime] = {}
        watchdog_state = WatchdogState()
        watchdog_notifier = TelegramNotifier(settings)
        periodic = None if args.no_periodic or args.mode == "off" else PeriodicRunner()
        last_live_monitor = 0.0
        while True:
            if args.live and time.monotonic() - last_live_monitor >= 300:
                monitor_live(strategies)
                last_live_monitor = time.monotonic()
            now = datetime.now(UTC)
            due = [
                name
                for name in due_strategies(strategies, last_run, now)
                if name not in retry_at or now >= retry_at[name]
            ]
            code = 0
            if due:
                retry: set[str] = set()
                code = run_once(strategies=due, mode=args.mode, live=args.live, retry_out=retry)
                for name in due:
                    spec = find_spec(name)
                    key = spec.control if spec else name
                    retry_at.pop(name, None)
                    if key in DAILY_STRATEGIES and (code != 0 or name in retry):
                        last_run.pop(key, None)
                        retry_at[name] = now + DAILY_RETRY
                    else:
                        last_run[key] = now
            if code not in (0, 1):
                sys.exit(code)
            if with_chain:
                last_chain = maybe_run_chain_scan(last_chain)
            if periodic is not None:
                periodic.tick()
            maybe_run_watchdog(
                watchdog_state,
                now_ts=time.time(),
                settings=settings,
                notifier=watchdog_notifier,
            )
            time.sleep(max(5, settings.exec_live_tick_seconds))
    else:
        sys.exit(run_once(strategies=strategies, mode=args.mode, live=args.live))


if __name__ == "__main__":
    main()
