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
