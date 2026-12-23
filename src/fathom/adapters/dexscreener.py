from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

from fathom.core.config import Settings, get_settings


class DexScreenerAdapter:
    """Public DexScreener API client (no key)."""

    base = "https://api.dexscreener.com"

    def __init__(
        self,
        settings: Settings | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._client = client
        self._owns = client is None

    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=30.0, headers={"User-Agent": "fathom-chain/0.4"})
        return self._client

    def close(self) -> None:
        if self._owns and self._client is not None:
            self._client.close()
            self._client = None

    def list_boost_tokens(self) -> list[dict[str, Any]]:
        resp = self._http().get(f"{self.base}/token-boosts/top/v1")
        resp.raise_for_status()
        data = resp.json()
        return data if isinstance(data, list) else []

    def list_latest_profiles(self) -> list[dict[str, Any]]:
        resp = self._http().get(f"{self.base}/token-profiles/latest/v1")
        resp.raise_for_status()
        data = resp.json()
        return data if isinstance(data, list) else []

    def pairs_for_tokens(self, token_addresses: list[str]) -> list[dict[str, Any]]:
        """Fetch pairs for up to 30 token addresses (comma-separated)."""
        if not token_addresses:
            return []
        addrs = ",".join(token_addresses[:30])
        resp = self._http().get(f"{self.base}/latest/dex/tokens/{addrs}")
        resp.raise_for_status()
        data = resp.json()
        pairs = data.get("pairs") if isinstance(data, dict) else None
        return pairs if isinstance(pairs, list) else []

    def pairs_by_addresses(self, chain_id: str, pair_addresses: list[str]) -> list[dict[str, Any]]:
        """Fetch specific pairs on a chain for forward-return marking (up to 30)."""
        if not chain_id or not pair_addresses:
            return []
        addrs = ",".join(pair_addresses[:30])
        resp = self._http().get(f"{self.base}/latest/dex/pairs/{chain_id}/{addrs}")
        resp.raise_for_status()
        data = resp.json()
        pairs = data.get("pairs") if isinstance(data, dict) else None
        return pairs if isinstance(pairs, list) else []

    def search(self, query: str) -> list[dict[str, Any]]:
        resp = self._http().get(f"{self.base}/latest/dex/search", params={"q": query})
        resp.raise_for_status()
        data = resp.json()
        pairs = data.get("pairs") if isinstance(data, dict) else None
        return pairs if isinstance(pairs, list) else []

    @staticmethod
    def normalize_pair(raw: dict[str, Any]) -> dict[str, Any] | None:
        chain_id = str(raw.get("chainId") or "")
        pair_address = str(raw.get("pairAddress") or "")
        if not chain_id or not pair_address:
            return None
        base = raw.get("baseToken") or {}
        quote = raw.get("quoteToken") or {}
        vol = raw.get("volume") or {}
        ch = raw.get("priceChange") or {}
        txns = raw.get("txns") or {}
        h1 = txns.get("h1") or {}
        liq = raw.get("liquidity") or {}
        created_ms = raw.get("pairCreatedAt")
        created: datetime | None = None
        if isinstance(created_ms, (int, float)) and created_ms > 0:
            created = datetime.fromtimestamp(created_ms / 1000.0, tz=UTC)
        return {
            "chain_id": chain_id,
            "pair_address": pair_address.lower(),
            "base_symbol": str(base.get("symbol") or ""),
            "quote_symbol": str(quote.get("symbol") or ""),
            "dex_id": str(raw.get("dexId") or ""),
            "url": str(raw.get("url") or ""),
            "price_usd": _float(raw.get("priceUsd")),
            "liquidity_usd": _float(liq.get("usd")),
            "volume_h1": _float(vol.get("h1")),
            "volume_h24": _float(vol.get("h24")),
            "price_change_m5": _float(ch.get("m5")),
            "price_change_h1": _float(ch.get("h1")),
            "price_change_h24": _float(ch.get("h24")),
            "txns_h1_buys": _int(h1.get("buys")),
            "txns_h1_sells": _int(h1.get("sells")),
            "fdv": _float(raw.get("fdv")),
            "pair_created_at": created,
            "raw": raw,
        }


def _float(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _int(v: Any) -> int | None:
    if v is None or v == "":
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None
