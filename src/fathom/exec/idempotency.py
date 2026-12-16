from __future__ import annotations

import hashlib


def client_order_id(strategy: str, signal_key: str) -> str:
    raw = f"{strategy}|{signal_key}".encode()
    return hashlib.sha256(raw).hexdigest()
