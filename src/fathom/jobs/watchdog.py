"""Tell a human when a scheduled job silently stops running.

`scan` and `settle` run on GitHub Actions, so nothing inside them can report that they
did not start. The always-on exec loop checks `job_runs` instead and sends a Telegram
message, at most once per job per cooldown window.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from fathom.db.connection import connection

logger = logging.getLogger("fathom.watchdog")

# Roughly 1.5x the schedule: scan every 2h, settle daily, chain_scan every ~5 min.
THRESHOLD_MINUTES: dict[str, float] = {
    "scan": 180.0,
    "settle": 26 * 60.0,
    "chain_scan": 30.0,
}
ALERT_COOLDOWN = timedelta(hours=6)
CHECK_INTERVAL_SECONDS = 3600.0


@dataclass
class WatchdogState:
    last_check: float = 0.0
    last_alert: dict[str, datetime] = field(default_factory=dict)


def _aware(ts: datetime) -> datetime:
    return ts if ts.tzinfo else ts.replace(tzinfo=UTC)


def find_stalled(
    rows: list[dict[str, Any]],
    now: datetime,
    thresholds: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    """Latest run per job that is older than its threshold. Jobs that never ran are skipped."""
    limits = thresholds or THRESHOLD_MINUTES
    out: list[dict[str, Any]] = []
    for row in rows:
        name = str(row["job_name"])
        limit = limits.get(name)
        stamp = row.get("finished_at") or row.get("started_at")
        if limit is None or stamp is None:
            continue
        age = (now - _aware(stamp)).total_seconds() / 60.0
        if age > limit:
            out.append(
                {
                    "job": name,
                    "age_minutes": age,
                    "threshold_minutes": limit,
                    "status": str(row.get("status") or ""),
                }
            )
    out.sort(key=lambda item: list(limits).index(item["job"]))
    return out


def run_watchdog(
    rows: list[dict[str, Any]],
    notifier: Any,
    state: WatchdogState,
    now: datetime,
) -> list[str]:
    """Send alerts for newly stalled jobs. Returns the names that were alerted."""
    stalled = find_stalled(rows, now)
    stalled_names = {item["job"] for item in stalled}
    for name in list(state.last_alert):
        if name not in stalled_names:
            del state.last_alert[name]  # recovered: the next stall alerts immediately

    if not getattr(notifier, "enabled", False):
        return []
    alerted: list[str] = []
    for item in stalled:
        name = item["job"]
        last = state.last_alert.get(name)
        if last is not None and now - last < ALERT_COOLDOWN:
            continue
        hours = item["age_minutes"] / 60.0
        text = (
            f"<b>Fathom job stalled: {name}</b>\n"
            f"last run {hours:.1f}h ago (expected within "
            f"{item['threshold_minutes'] / 60.0:.1f}h), status {item['status'] or 'unknown'}.\n"
            "Check the scheduler and recent logs."
        )
        try:
            notifier.send_text(text)
        except Exception:
            logger.warning("watchdog alert for %s failed to send", name, exc_info=True)
            continue
        state.last_alert[name] = now
        alerted.append(name)
    return alerted


def load_latest_runs(conn: Any) -> list[dict[str, Any]]:
    return [
        dict(r)
        for r in conn.execute(
            """
            SELECT DISTINCT ON (job_name) job_name, status, started_at, finished_at
            FROM job_runs
            WHERE job_name = ANY(%(names)s)
            ORDER BY job_name, started_at DESC
            """,
            {"names": list(THRESHOLD_MINUTES)},
        ).fetchall()
    ]


def maybe_run_watchdog(
    state: WatchdogState, *, now_ts: float, settings: Any, notifier: Any
) -> None:
    """Called from the exec loop; throttled and fully isolated from trading."""
    if now_ts - state.last_check < CHECK_INTERVAL_SECONDS:
        return
    state.last_check = now_ts
    try:
        with connection(settings) as conn:
            rows = load_latest_runs(conn)
        alerted = run_watchdog(rows, notifier, state, datetime.now(UTC))
        if alerted:
            logger.warning("watchdog alerted: %s", alerted)
    except Exception:
        logger.exception("watchdog failed (isolated)")

