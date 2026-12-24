from __future__ import annotations

import hashlib
from typing import Literal

Variant = Literal["informed", "blind"]

# The informed arm keeps its original version tag so settled history stays attached to it.
PROMPT_VERSION = "v0.1.0"
BLIND_PROMPT_VERSION = "v0.1.0-blind"

ESTIMATE_SYSTEM = """You estimate the true probability that a prediction market resolves YES.
Respond with a single JSON object only, no markdown, keys:
p (number 0-1), rationale (string), counterargument (string), confidence (number 0-1).
Be calibrated. Do not anchor blindly to the market price; use it as one input."""

ESTIMATE_USER_TEMPLATE = """Market question: {question}
Venue: {venue}
Market id: {market_id}
Current YES price (m): {m}
Liquidity: {liquidity}
Volume 24h: {volume_24h}
Hours to end: {hours_to_end}
Category: {category}

Return JSON only."""

# Control arm: the model never sees the crowd's number, so any skill it shows is its own.
ESTIMATE_SYSTEM_BLIND = """You estimate the true probability that a prediction event resolves YES.
Respond with a single JSON object only, no markdown, keys:
p (number 0-1), rationale (string), counterargument (string), confidence (number 0-1).
Be calibrated. Reason from base rates and what you know about the question."""

ESTIMATE_USER_TEMPLATE_BLIND = """Question: {question}
Hours to end: {hours_to_end}
Category: {category}

Return JSON only."""


def variant_for_market(market_id: str) -> Variant:
    """Fixed 50/50 split so a market always lands in the same arm."""
    digest = hashlib.sha256(market_id.encode("utf-8")).digest()
    return "blind" if digest[0] % 2 else "informed"


def prompt_version_for(variant: str) -> str:
    return BLIND_PROMPT_VERSION if variant == "blind" else PROMPT_VERSION
