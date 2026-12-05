"""In-memory news store: de-duplicates the same story across outlets and
keeps track of who reported it (corroboration)."""

from __future__ import annotations

import hashlib
import re
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from ..models import Headline, utcnow

STOP = {"the", "a", "an", "to", "of", "in", "on", "for", "and", "as", "at", "by", "is", "after", "with", "from", "its", "it"}


def _words(title: str) -> frozenset[str]:
    return frozenset(w for w in re.findall(r"[a-z0-9$]+", title.lower()) if w not in STOP and len(w) > 1)


def similarity(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


@dataclass
class NewsItem:
    id: str
    title: str
    url: str | None
    source: str
    tier: str
    trust: float
    published_at: datetime
    first_seen: datetime
    coins: tuple[str, ...]
    categories: tuple[str, ...]
    impact: str
    sentiment: str
    sentiment_confidence: float
    author: str | None = None
    sources: list[str] = field(default_factory=list)
    urls: dict[str, str] = field(default_factory=dict)
    _words: frozenset[str] = field(default=frozenset(), repr=False)

    @property
    def corroborated(self) -> bool:
        return len(self.sources) >= 2

    @property
    def effective_trust(self) -> float:
        """Trust of the best source, nudged up when several outlets agree."""
        return round(min(1.5, self.trust * min(1.5, 1 + 0.25 * (len(self.sources) - 1))), 3)

    def to_headline(self) -> Headline:
        return Headline(self.title, self.source, self.published_at, self.coins, self.url, self.trust, tuple(self.sources))

    def to_dict(self) -> dict:
        return {
            "id": self.id, "title": self.title, "url": self.url, "source": self.source, "tier": self.tier,
            "trust": self.trust, "effective_trust": self.effective_trust, "published_at": self.published_at.isoformat(),
            "first_seen": self.first_seen.isoformat(), "coins": list(self.coins), "categories": list(self.categories),
            "impact": self.impact, "sentiment": self.sentiment, "sentiment_confidence": round(self.sentiment_confidence, 2),
            "author": self.author, "reported_by": self.sources, "corroborated": self.corroborated, "links": self.urls,
        }


class NewsStore:
    def __init__(self, max_items: int = 3000, dedupe_hours: float = 12, threshold: float = 0.55):
        self.items: deque[NewsItem] = deque(maxlen=max_items)
        self.dedupe_window = timedelta(hours=dedupe_hours)
        self.threshold = threshold
        self._seen_urls: set[str] = set()

    @staticmethod
    def make_id(title: str, url: str | None) -> str:
        return hashlib.sha1((url or title).encode()).hexdigest()[:12]

    def add(self, item: NewsItem) -> tuple[NewsItem, bool]:
        """Insert, or merge into an existing story. Returns (stored item, is_new_story)."""
        if item.url and item.url in self._seen_urls:
            existing = next((i for i in self.items if item.url in i.urls.values() or i.url == item.url), None)
            if existing:
                return existing, False
        item._words = _words(item.title)
        for existing in reversed(self.items):
            if abs(existing.published_at - item.published_at) > self.dedupe_window:
                continue
            if similarity(existing._words, item._words) >= self.threshold:
                self._merge(existing, item)
                return existing, False
        if not item.sources:
            item.sources = [item.source]
        if item.url:
            item.urls.setdefault(item.source, item.url)
            self._seen_urls.add(item.url)
        self.items.append(item)
        return item, True

    def _merge(self, existing: NewsItem, new: NewsItem) -> None:
        if new.source not in existing.sources:
            existing.sources.append(new.source)
        if new.url:
            existing.urls.setdefault(new.source, new.url)
            self._seen_urls.add(new.url)
        existing.coins = tuple(dict.fromkeys(existing.coins + new.coins))
        existing.categories = tuple(dict.fromkeys(existing.categories + new.categories))
        if new.trust > existing.trust:  # lead with the most trusted outlet
            existing.title, existing.url, existing.source, existing.tier, existing.trust = new.title, new.url, new.source, new.tier, new.trust
        rank = {"low": 0, "medium": 1, "high": 2}
        if rank[new.impact] > rank[existing.impact]:
            existing.impact = new.impact
        existing.published_at = min(existing.published_at, new.published_at)

    def query(
        self,
        coin: str | None = None,
        since: datetime | None = None,
        min_trust: float = 0.0,
        impact: str | None = None,
        tier: str | None = None,
        include_market: bool = True,
        limit: int = 50,
    ) -> list[NewsItem]:
        rank = {"low": 0, "medium": 1, "high": 2}
        out = []
        for it in sorted(self.items, key=lambda i: i.published_at, reverse=True):
            if since and it.published_at < since:
                continue
            if coin and coin.upper() not in it.coins and not (include_market and "MARKET" in it.coins):
                continue
            if it.effective_trust < min_trust:
                continue
            if impact and rank[it.impact] < rank[impact]:
                continue
            if tier and it.tier != tier:
                continue
            out.append(it)
            if len(out) >= limit:
                break
        return out

    def headlines(self, hours: float = 24, now: datetime | None = None) -> list[Headline]:
        cutoff = (now or utcnow()) - timedelta(hours=hours)
        return [i.to_headline() for i in self.items if i.published_at >= cutoff]
