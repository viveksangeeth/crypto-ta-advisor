"""NewsHub: polls every source on its own schedule and keeps the store fresh.

- Each source runs in its own asyncio task, with exponential backoff on errors,
  so one slow or blocked site never delays the others.
- New stories are tagged, classified and de-duplicated, then pushed to every
  live subscriber (the /v1/news/stream endpoint).
- Breaking alerts fire for high-impact stories from trusted sources, or once a
  story is confirmed by a second outlet. The first poll of each source only
  fills the backlog and never alerts.
"""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import httpx

from ..engines.sentiment import MARKET, Classifier, KeywordClassifier
from ..models import utcnow
from . import tagging
from .parsers import PARSERS, RawItem
from .sources import Source, default_sources
from .store import NewsItem, NewsStore

log = logging.getLogger("ta_advisor.news")

ALERT_FRESH_MINUTES = 60
MAX_AGE_HOURS = 48


@dataclass
class SourceHealth:
    ok: bool | None = None
    last_poll: datetime | None = None
    last_success: datetime | None = None
    last_error: str | None = None
    items_seen: int = 0
    failures: int = 0
    warmed_up: bool = False


@dataclass
class NewsEvent:
    type: str          # "news" | "alert" | "update"
    item: NewsItem
    reason: str | None = None

    def to_dict(self) -> dict:
        return {"type": self.type, "reason": self.reason, "item": self.item.to_dict()}


@dataclass
class NewsHub:
    sources: list[Source] = field(default_factory=default_sources)
    store: NewsStore = field(default_factory=NewsStore)
    classifier: Classifier = field(default_factory=KeywordClassifier)
    client: httpx.AsyncClient | None = None
    health: dict[str, SourceHealth] = field(default_factory=dict)
    alerts: deque = field(default_factory=lambda: deque(maxlen=200))
    _subscribers: set[asyncio.Queue] = field(default_factory=set)
    _tasks: list[asyncio.Task] = field(default_factory=list)
    _alerted: set[str] = field(default_factory=set)

    # ---- lifecycle -------------------------------------------------------
    @property
    def running(self) -> bool:
        return any(not t.done() for t in self._tasks)

    async def start(self) -> None:
        if self.running:
            return
        self.client = self.client or httpx.AsyncClient(
            timeout=12, follow_redirects=True, headers={"User-Agent": "crypto-ta-advisor/0.2 (news reader)"}
        )
        for s in self.sources:
            self.health.setdefault(s.name, SourceHealth())
            self._tasks.append(asyncio.create_task(self._loop(s), name=f"news:{s.name}"))

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        if self.client:
            await self.client.aclose()
            self.client = None

    async def _loop(self, source: Source) -> None:
        delay = source.poll_seconds
        while True:
            try:
                await self.poll(source)
                delay = source.poll_seconds
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001  keep polling whatever a source does
                h = self.health[source.name]
                h.ok, h.last_error, h.failures = False, f"{type(e).__name__}: {e}"[:300], h.failures + 1
                delay = min(source.poll_seconds * 2 ** min(h.failures, 5), 1800)
                log.warning("news source %s failed: %s", source.name, h.last_error)
            await asyncio.sleep(delay)

    # ---- polling ----------------------------------------------------------
    async def fetch(self, source: Source) -> list[RawItem]:
        assert self.client is not None, "call start() first"
        p = source.params
        headers: dict[str, str] = {}
        if source.kind == "rss":
            r = await self.client.get(source.url)
            r.raise_for_status()
            return PARSERS["rss"](r.text)
        if source.kind == "bybit_announcements":
            params = {"locale": "en-US", "limit": 20}
        elif source.kind == "binance_announcements":
            params = {"type": 1, "pageNo": 1, "pageSize": 20}
        elif source.kind == "bluesky":
            params = {"actor": p["actor"], "limit": 30, "filter": "posts_no_replies"}
        elif source.kind == "cryptopanic":
            params = {"auth_token": p["token"], "public": "true", "kind": "news"}
        elif source.kind == "x_search":
            accounts = " OR ".join(f"from:{a}" for a in p["accounts"])
            params = {"query": f"({accounts}) -is:retweet -is:reply", "max_results": 25,
                      "tweet.fields": "created_at,author_id", "expansions": "author_id", "user.fields": "username"}
            headers["Authorization"] = f"Bearer {p['token']}"
        else:
            raise ValueError(f"unknown source kind {source.kind}")
        r = await self.client.get(source.url, params=params, headers=headers)
        r.raise_for_status()
        return PARSERS[source.kind](r.json())

    async def poll(self, source: Source) -> list[NewsEvent]:
        h = self.health.setdefault(source.name, SourceHealth())
        h.last_poll = utcnow()
        raw = await self.fetch(source)
        events = self.ingest(source, raw, alert=h.warmed_up)
        h.ok, h.last_success, h.last_error, h.failures, h.warmed_up = True, utcnow(), None, 0, True
        h.items_seen += len(raw)
        return events

    # ---- processing -------------------------------------------------------
    def build_item(self, source: Source, raw: RawItem, trust: float | None = None) -> NewsItem:
        trust = source.trust if trust is None else trust
        coins = tuple(dict.fromkeys(raw.coins + tagging.tag_coins(raw.title)))
        if source.market_wide and MARKET not in coins:
            coins = coins + (MARKET,)
        label, conf = self.classifier.classify(raw.title)
        return NewsItem(
            id=NewsStore.make_id(raw.title, raw.url), title=raw.title, url=raw.url, source=source.name, tier=source.tier,
            trust=trust, published_at=raw.published_at, first_seen=utcnow(), coins=coins,
            categories=tagging.categories(raw.title), impact=tagging.impact(raw.title, trust),
            sentiment=label, sentiment_confidence=conf, author=raw.author,
        )

    def ingest(self, source: Source, raw_items: list[RawItem], alert: bool = True) -> list[NewsEvent]:
        now = utcnow()
        events: list[NewsEvent] = []
        accounts = source.params.get("accounts") or {}
        for raw in sorted(raw_items, key=lambda r: r.published_at):
            if not raw.title or now - raw.published_at > timedelta(hours=MAX_AGE_HOURS):
                continue
            item = self.build_item(source, raw, accounts.get(raw.author) if raw.author in accounts else None)
            stored, is_new = self.store.add(item)
            if is_new:
                events.append(NewsEvent("news", stored))
            elif len(stored.sources) == 2 and stored.sources[-1] == source.name:
                events.append(NewsEvent("update", stored, f"confirmed by {source.name}"))
            else:
                continue
            fresh = now - stored.published_at <= timedelta(minutes=ALERT_FRESH_MINUTES)
            if alert and fresh and stored.id not in self._alerted and self._is_alert(stored):
                why = "high-impact story from a trusted source" if is_new else f"high-impact story confirmed by {len(stored.sources)} sources"
                events.append(self._alert(stored, why))
        for ev in events:
            self._publish(ev)
        return events

    @staticmethod
    def _is_alert(item: NewsItem) -> bool:
        return item.impact == "high" and (item.trust >= 0.85 or item.corroborated)

    def _alert(self, item: NewsItem, reason: str) -> NewsEvent:
        self._alerted.add(item.id)
        ev = NewsEvent("alert", item, reason)
        self.alerts.append(ev)
        return ev

    def push(self, title: str, source_name: str = "webhook", url: str | None = None, trust: float = 0.6,
             published_at: datetime | None = None, coins: tuple[str, ...] = ()) -> list[NewsEvent]:
        """Add an item from outside (your own scripts, a TradingView alert, a Telegram bot)."""
        src = Source(source_name, "push", "", "social", trust, 0)
        return self.ingest(src, [RawItem(title, url, published_at or utcnow(), None, coins)], alert=True)

    # ---- live subscribers ---------------------------------------------------
    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subscribers.discard(q)

    def _publish(self, ev: NewsEvent) -> None:
        for q in list(self._subscribers):
            try:
                q.put_nowait(ev)
            except asyncio.QueueFull:
                pass  # a slow client misses events rather than slowing everyone down
