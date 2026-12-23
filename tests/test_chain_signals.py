from datetime import UTC, datetime, timedelta

from fathom.adapters.dexscreener import DexScreenerAdapter
from fathom.chain.signals import score_pair


def test_volume_spike():
    pair = {
        "liquidity_usd": 100_000,
        "volume_h1": 30_000,
        "volume_h24": 40_000,  # avg ~1667 → ratio ~18
        "price_change_m5": 1.0,
        "txns_h1_buys": 1,
        "txns_h1_sells": 1,
    }
    sigs = score_pair(pair)
    kinds = {s.kind for s in sigs}
    assert "volume_spike" in kinds


def test_rejects_low_liquidity():
    assert score_pair({"liquidity_usd": 1000, "volume_h1": 1e9, "volume_h24": 1}) == []


def test_price_move_and_new_pool():
    now = datetime.now(UTC)
    pair = {
        "liquidity_usd": 80_000,
        "volume_h1": 100,
        "volume_h24": 10_000,
        "price_change_m5": -12.0,
        "pair_created_at": now - timedelta(hours=2),
        "txns_h1_buys": 1,
        "txns_h1_sells": 1,
    }
    kinds = {s.kind for s in score_pair(pair, now=now)}
    assert "price_move" in kinds
    assert "new_pool" in kinds


def test_buy_pressure():
    pair = {
        "liquidity_usd": 60_000,
        "volume_h1": 100,
        "volume_h24": 10_000,
        "price_change_m5": 0.1,
        "txns_h1_buys": 40,
        "txns_h1_sells": 10,
    }
    kinds = {s.kind for s in score_pair(pair)}
    assert "buy_pressure" in kinds


def test_normalize_pair():
    raw = {
        "chainId": "solana",
        "pairAddress": "AbC",
        "dexId": "raydium",
        "url": "https://dexscreener.com/solana/abc",
        "priceUsd": "1.5",
        "baseToken": {"symbol": "AAA"},
        "quoteToken": {"symbol": "SOL"},
        "volume": {"h1": 10, "h24": 100},
        "priceChange": {"m5": 2, "h1": 3, "h24": 4},
        "txns": {"h1": {"buys": 5, "sells": 2}},
        "liquidity": {"usd": 90000},
        "fdv": 1e6,
        "pairCreatedAt": 1_700_000_000_000,
    }
    n = DexScreenerAdapter.normalize_pair(raw)
    assert n is not None
    assert n["chain_id"] == "solana"
    assert n["pair_address"] == "abc"
    assert n["liquidity_usd"] == 90000


def test_forward_return_and_summary_by_kind():
    import pytest

    from fathom.chain.signals import forward_return, summarize_signal_returns

    assert forward_return(0.001, 0.0015) == pytest.approx(0.5)
    assert forward_return(0.0, 1.0) is None
    assert forward_return(1.0, None) is None

    summary = summarize_signal_returns(
        [
            {"kind": "buy_pressure", "ret_1h": 0.10, "ret_4h": 0.20, "ret_24h": None},
            {"kind": "buy_pressure", "ret_1h": -0.05, "ret_4h": -0.10, "ret_24h": -0.20},
            {"kind": "volume_spike", "ret_1h": None, "ret_4h": None, "ret_24h": None},
        ]
    )
    bp = summary["buy_pressure"]
    assert bp["total"] == 2
    assert bp["n_4h"] == 2
    assert bp["win_rate_4h"] == pytest.approx(0.5)
    assert bp["mean_ret_4h"] == pytest.approx(0.05)
    vs = summary["volume_spike"]
    assert vs["total"] == 1
    assert vs["n_4h"] == 0
    assert vs["win_rate_4h"] is None


def test_run_chain_scan_deduplicates_within_cooldown_and_backfills(monkeypatch):
    from fathom.core.config import Settings
    from fathom.jobs import chain_scan

    inserted: list[dict] = []
    recent_keys: set[tuple[str, str, str]] = set()
    backfill_calls = 0

    class FakeAdapter:
        def list_boost_tokens(self):
            return [{"tokenAddress": "tok1"}]

        def list_latest_profiles(self):
            return []

        def search(self, _q: str):
            return []

        def pairs_for_tokens(self, _addrs):
            return [
                {
                    "chainId": "solana",
                    "pairAddress": "ZOGE1",
                    "dexId": "raydium",
                    "url": "https://dexscreener.com/solana/zoge1",
                    "priceUsd": "0.002",
                    "baseToken": {"symbol": "ZOGE"},
                    "quoteToken": {"symbol": "SOL"},
                    "volume": {"h1": 2500, "h24": 120000},
                    "priceChange": {"m5": 1.0, "h1": 2.0, "h24": 10.0},
                    "txns": {"h1": {"buys": 100, "sells": 30}},
                    "liquidity": {"usd": 75000},
                }
            ]

        def pairs_by_addresses(self, _chain_id: str, _addrs: list[str]):
            return []

        def close(self):
            pass

    monkeypatch.setattr(chain_scan.repos, "upsert_chain_pair", lambda *_a, **_k: None)
    monkeypatch.setattr(
        chain_scan.repos,
        "has_recent_chain_signal",
        lambda _c, *, chain_id, pair_address, kind, cooldown_minutes=60: (
            chain_id,
            pair_address,
            kind,
        )
        in recent_keys,
    )

    def _insert(_c, **kw):
        inserted.append(kw)
        recent_keys.add((kw["chain_id"], kw["pair_address"], kw["kind"]))
        return len(inserted)

    def _backfill(_c):
        nonlocal backfill_calls
        backfill_calls += 1
        return {"ret_1h": 2, "ret_4h": 1, "ret_24h": 0}

    monkeypatch.setattr(chain_scan.repos, "insert_chain_signal", _insert)
    monkeypatch.setattr(chain_scan.repos, "list_chain_pairs_needing_eval", lambda *_a, **_k: [])
    monkeypatch.setattr(chain_scan.repos, "backfill_chain_signal_returns", _backfill)

    settings = Settings.model_validate({})
    first = chain_scan.run_chain_scan(None, settings, FakeAdapter())  # type: ignore[arg-type]
    assert first["signals"] == 1
    assert first["dedup_skipped"] == 0
    assert inserted[0]["entry_price_usd"] == 0.002
    assert first["backfilled"] == {"ret_1h": 2, "ret_4h": 1, "ret_24h": 0}

    # Immediate second scan within 60m cooldown must skip duplicate ZOGE buy_pressure
    second = chain_scan.run_chain_scan(None, settings, FakeAdapter())  # type: ignore[arg-type]
    assert second["signals"] == 0
    assert second["dedup_skipped"] == 1
    assert len(inserted) == 1
    assert backfill_calls == 2

