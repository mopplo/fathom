PROMPT_VERSION = "v0.1.0"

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
