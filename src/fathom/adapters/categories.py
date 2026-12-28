"""Coarse market categories for calibration buckets.

Polymarket's Gamma API leaves `category` empty and `groupItemTitle` is only a label
inside an event ("Spread -4.5", "46,000"), so neither can bucket forecasts. This maps a
market, its event title, series slug and ticker to one of a few stable buckets.
"""

from __future__ import annotations

import re
from typing import Any

_SPORTS = re.compile(
    r"\b(nba|nfl|nhl|mlb|ncaa|epl|premier league|la liga|serie a|bundesliga|ligue 1|"
    r"champions league|uefa|fifa|world cup|olympics?|tennis|atp|wta|itf|golf|pga|ufc|"
    r"mma|boxing|f1|formula 1|grand prix|cricket|big bash|ipl|kbl|nascar|rugby|"
    r"dota 2|counter-strike|cs2|league of legends|valorant|esports?|super bowl|"
    r"stanley cup|playoffs?|moneyline|vs\.?)\b",
    re.IGNORECASE,
)
_CRYPTO = re.compile(
    r"\b(bitcoin|btc|ethereum|ether|eth|solana|sol|xrp|dogecoin|doge|crypto|"
    r"cryptocurrency|token|airdrop|satoshi|stablecoin|coinbase|binance|defi|nft|"
    r"memecoin|altcoin)\b",
    re.IGNORECASE,
)
_ECONOMICS = re.compile(
    r"\b(fed|fomc|interest rates?|rate cuts?|recession|inflation|cpi|gdp|"
    r"unemployment|jobs report|tariffs?|treasury|s&p|nasdaq|dow jones|stock market|"
    r"oil price|gold price|crude)\b",
    re.IGNORECASE,
)
_TECH = re.compile(
    r"\b(ai|openai|anthropic|gemini|chatgpt|llm|nvidia|h100|b200|b300|gpu|"
    r"jensen huang|sam altman|semiconductor|spacex|starship|tesla|apple|microsoft|"
    r"google|meta|ceo|ipo)\b",
    re.IGNORECASE,
)
_POLITICS = re.compile(
    r"\b(election|elected|president|presidential|nominee|nomination|senate|congress|"
    r"parliament|prime minister|minister|governor|mayor|trump|biden|putin|zelensky|"
    r"xi jinping|netanyahu|war|invade|invasion|ceasefire|military|strike on|"
    r"leadership|blockade|custody|signed into law|sanctions?|nato|un security|"
    r"impeach|leader of|regime|coup|resign(ation)?|out as)\b",
    re.IGNORECASE,
)
_CULTURE = re.compile(
    r"\b(movie|film|box office|oscars?|grammys?|emmys?|album|song|taylor swift|"
    r"tweets?|post \d|youtube|tiktok|streamer|netflix|avengers|marvel|celebrity|"
    r"married|pregnant)\b",
    re.IGNORECASE,
)

# Order matters: the first bucket that matches wins.
_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("crypto", _CRYPTO),
    ("economics", _ECONOMICS),
    ("tech", _TECH),
    ("politics", _POLITICS),
    ("culture", _CULTURE),
)


CATEGORIES = frozenset({"sports", "crypto", "economics", "tech", "politics", "culture", "other"})


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def classify_market(row: dict[str, Any]) -> str:
    """Return one of: sports, crypto, economics, tech, politics, culture, other."""
    explicit = _text(row.get("category")).lower()
    if explicit in CATEGORIES and explicit != "other":
        return explicit

    events = row.get("events")
    event: dict[str, Any] = {}
    if isinstance(events, list) and events and isinstance(events[0], dict):
        event = events[0]

    if _text(row.get("sportsMarketType")):
        return "sports"

    question = _text(row.get("question") or row.get("title"))
    text = " ".join(
        part
        for part in (
            question,
            _text(event.get("title")),
            _text(event.get("seriesSlug")).replace("-", " "),
            _text(event.get("ticker")).replace("-", " "),
        )
        if part
    )
    # Crypto and macro words beat generic sports words ("Bitcoin vs. ...").
    for name, pattern in _RULES[:2]:
        if pattern.search(text):
            return name
    if _SPORTS.search(text):
        return "sports"
    for name, pattern in _RULES[2:]:
        if pattern.search(text):
            return name
    return "other"
