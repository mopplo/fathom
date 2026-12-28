from __future__ import annotations

import logging
import sys
from typing import Any

from fathom.adapters.dexscreener import DexScreenerAdapter
from fathom.chain.signals import score_pair
from fathom.core.config import Settings, get_settings
from fathom.db import repos
from fathom.db.connection import connection

logger = logging.getLogger("fathom.chain_scan")

SIGNAL_COOLDOWN_MINUTES = 60
PENDING_PAIR_REFRESH_LIMIT = 100


def collect_token_addresses(adapter: DexScreenerAdapter) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for item in adapter.list_boost_tokens() + adapter.list_latest_profiles():
        addr = str(item.get("tokenAddress") or "").strip()
        if not addr or addr.lower() in seen:
            continue
        seen.add(addr.lower())
        ordered.append(addr)
    # Seed a few liquid majors via search if boosts are thin
    if len(ordered) < 10:
        for q in ("SOL", "ETH", "BASE"):
            for p in adapter.search(q)[:8]:
                base = (p.get("baseToken") or {}).get("address")
                if base and str(base).lower() not in seen:
                    seen.add(str(base).lower())
                    ordered.append(str(base))
    return ordered


def run_chain_scan(
    conn: Any, settings: Settings, adapter: DexScreenerAdapter | None = None
) -> dict:
    owns = adapter is None
    ad = adapter or DexScreenerAdapter(settings)
    detail: dict = {
        "pairs": 0,
        "signals": 0,
        "dedup_skipped": 0,
        "tokens": 0,
        "backfilled": {"ret_1h": 0, "ret_4h": 0, "ret_24h": 0},
    }
    try:
        tokens = collect_token_addresses(ad)
        detail["tokens"] = len(tokens)
        pairs_raw: list[dict] = []
        for i in range(0, len(tokens), 30):
            batch = tokens[i : i + 30]
            pairs_raw.extend(ad.pairs_for_tokens(batch))

        normalized: list[dict] = []
        seen_pairs: set[tuple[str, str]] = set()
        for raw in pairs_raw:
            n = DexScreenerAdapter.normalize_pair(raw)
            if not n:
                continue
            key = (n["chain_id"], n["pair_address"])
            if key in seen_pairs:
                continue
            seen_pairs.add(key)
            normalized.append(n)

        normalized.sort(
            key=lambda p: float(p.get("volume_h24") or 0) + float(p.get("liquidity_usd") or 0),
            reverse=True,
        )
        normalized = normalized[: settings.chain_max_pairs]

        for pair in normalized:
            repos.upsert_chain_pair(conn, pair)
            detail["pairs"] += 1
            for sig in score_pair(
                pair,
                min_liquidity=settings.chain_min_liquidity,
                volume_spike_ratio=settings.chain_volume_spike_ratio,
                price_move_m5_pct=settings.chain_price_move_m5_pct,
            ):
                if repos.has_recent_chain_signal(
                    conn,
                    chain_id=pair["chain_id"],
                    pair_address=pair["pair_address"],
                    kind=sig.kind,
                    cooldown_minutes=SIGNAL_COOLDOWN_MINUTES,
                ):
                    detail["dedup_skipped"] += 1
                    continue
                snap = {k: v for k, v in pair.items() if k != "raw"}
                if snap.get("pair_created_at") is not None:
                    snap["pair_created_at"] = snap["pair_created_at"].isoformat()
                entry_px = pair.get("price_usd")
                repos.insert_chain_signal(
                    conn,
                    chain_id=pair["chain_id"],
                    pair_address=pair["pair_address"],
                    kind=sig.kind,
                    score=sig.score,
                    reason=sig.reason,
                    snapshot=snap,
                    entry_price_usd=float(entry_px) if entry_px is not None else None,
                )
                detail["signals"] += 1

        # Refresh prices of older signaled pairs that dropped off boosts before backfilling returns
        pending = repos.list_chain_pairs_needing_eval(conn, limit=PENDING_PAIR_REFRESH_LIMIT)
        by_chain: dict[str, list[str]] = {}
        for cid, paddr in pending:
            if (cid, paddr) not in seen_pairs:
                by_chain.setdefault(cid, []).append(paddr)
        for cid, addrs in by_chain.items():
            for i in range(0, len(addrs), 30):
                try:
                    for raw in ad.pairs_by_addresses(cid, addrs[i : i + 30]):
                        n = DexScreenerAdapter.normalize_pair(raw)
                        if n:
                            repos.upsert_chain_pair(conn, n)
                except Exception:
                    logger.warning("eval pair refresh failed on %s", cid, exc_info=True)

        detail["backfilled"] = repos.backfill_chain_signal_returns(conn)
        return detail
    finally:
        if owns:
            ad.close()


def run() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = get_settings()
    adapter = DexScreenerAdapter(settings)
    try:
        with connection(settings) as conn:
            job_id = repos.start_job_run(conn, "chain_scan")
            conn.commit()
            try:
                detail = run_chain_scan(conn, settings, adapter)
                repos.finish_job_run(conn, job_id, status="ok", detail=detail)
                conn.commit()
                logger.info("chain_scan done: %s", detail)
                return 0
            except Exception as exc:
                logger.exception("chain_scan failed")
                try:
                    conn.rollback()
                    repos.finish_job_run(
                        conn, job_id, status="error", detail={}, error=str(exc)
                    )
                    conn.commit()
                except Exception:
                    logger.exception("failed to record chain_scan error")
                return 1
    finally:
        adapter.close()


def main() -> None:
    sys.exit(run())


if __name__ == "__main__":
    main()
