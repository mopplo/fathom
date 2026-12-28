from __future__ import annotations

import logging
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import UTC
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

logger = logging.getLogger("fathom.news")

GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
GOOGLE_NEWS_URL = "https://news.google.com/rss/search"

_STOP = {
    "will", "the", "a", "an", "of", "in", "on", "by", "to", "be", "is", "are", "for", "and",
    "or", "at", "after", "before", "this", "that", "with", "from", "who", "what", "which",
    "does", "do", "did", "has", "have", "any", "than", "more", "less", "above", "below",
    "between", "end", "yes", "no", "vs", "win", "wins", "winner", "reach", "hit", "happen",
    "january", "february", "march", "april", "may", "june", "july", "august", "september",
    "october", "november", "december",
}
_PRICE_NEWS = re.compile(
    r"polymarket|kalshi|prediction market|betting odds|implied odds|traders (?:give|see)|"
    r"\bodds\b|\b\d+(?:\.\d+)?\s*%\s*(?:chance|probability)",
    re.IGNORECASE,
)


@dataclass
class NewsResult:
    headlines: list[str] = field(default_factory=list)
    status: str = "ok"  # ok | empty | error
    source: str = ""


def build_query(question: str) -> str:
    words = re.findall(r"[A-Za-z][A-Za-z'-]+", question)
    picked: list[str] = []
    for w in words:
        w = w.strip("'-")
        if len(w) < 3 or w.lower() in _STOP:
            continue
        if w.lower() not in {p.lower() for p in picked}:
            picked.append(w)
        if len(picked) == 3:
            break
    return " ".join(picked)


class GdeltNews:
    """Free GDELT DOC 2.0 headlines. Failures never prevent a forecast."""

    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        min_interval_s: float = 5.0,
    ) -> None:
        self._client = client
        self._owns_client = client is None
        self.min_interval_s = min_interval_s
        self._last_request: float | None = None
        self._disabled_until = 0.0
        self._cache: dict[str, NewsResult] = {}

    def close(self) -> None:
        if self._client is not None and self._owns_client:
            self._client.close()
            self._client = None

    def fetch(self, question: str) -> NewsResult:
        query = build_query(question)
        if not query:
            return NewsResult(status="empty")
        if query in self._cache:
            return self._cache[query]
        result = self._fetch_gdelt(query)
        if result.status != "ok":
            fallback = self._fetch_google(query)
            if fallback.status == "ok" or result.status == "error":
                result = fallback
        self._cache[query] = result
        return result

    def _fetch_google(self, query: str) -> NewsResult:
        try:
            if self._client is None:
                self._client = httpx.Client(timeout=10.0)
            resp = self._client.get(
                GOOGLE_NEWS_URL,
                params={
                    "q": f"{query} when:7d",
                    "hl": "en-US",
                    "gl": "US",
                    "ceid": "US:en",
                },
                follow_redirects=True,
            )
            resp.raise_for_status()
            root = ET.fromstring(resp.content)
            headlines: list[str] = []
            seen: set[str] = set()
            for item in root.findall("./channel/item"):
                title = " ".join(str(item.findtext("title") or "").split())[:240]
                if not title or title.lower() in seen or _PRICE_NEWS.search(title):
                    continue
                seen.add(title.lower())
                published = item.findtext("pubDate") or ""
                try:
                    date = parsedate_to_datetime(published).astimezone(UTC).date().isoformat()
                except (TypeError, ValueError):
                    date = ""
                headlines.append(f"{date}: {title}" if date else title)
                if len(headlines) >= 5:
                    break
            return NewsResult(
                headlines=headlines,
                status="ok" if headlines else "empty",
                source="google_news",
            )
        except Exception as exc:
            logger.warning("Google News fallback unavailable: %s", exc)
            return NewsResult(status="error")

    def _fetch_gdelt(self, query: str) -> NewsResult:
        if time.monotonic() < self._disabled_until:
            return NewsResult(status="error")
        try:
            if self._last_request is not None:
                wait = self.min_interval_s - (time.monotonic() - self._last_request)
                if wait > 0:
                    time.sleep(wait)
            if self._client is None:
                self._client = httpx.Client(timeout=10.0)
            self._last_request = time.monotonic()
            resp = self._client.get(
                GDELT_URL,
                params={
                    "query": f"{query} sourcelang:english",
                    "mode": "artlist",
                    "format": "json",
                    "maxrecords": "10",
                    "timespan": "7d",
                    "sort": "datedesc",
                },
            )
            resp.raise_for_status()
            data: Any = resp.json() if resp.text.strip() else {}
            articles = data.get("articles") or [] if isinstance(data, dict) else []
            headlines: list[str] = []
            seen: set[str] = set()
            for article in articles:
                if not isinstance(article, dict):
                    continue
                title = " ".join(str(article.get("title") or "").split())[:240]
                if not title or title.lower() in seen or _PRICE_NEWS.search(title):
                    continue
                seen.add(title.lower())
                date = str(article.get("seendate") or "")
                if len(date) >= 8 and date[:8].isdigit():
                    date = f"{date[:4]}-{date[4:6]}-{date[6:8]}"
                    headlines.append(f"{date}: {title}")
                else:
                    headlines.append(title)
                if len(headlines) >= 5:
                    break
            result = NewsResult(
                headlines=headlines, status="ok" if headlines else "empty", source="gdelt"
            )
        except Exception as exc:
            logger.warning("GDELT news unavailable: %s", exc)
            self._disabled_until = time.monotonic() + 600.0
            result = NewsResult(status="error")
        return result
