"""Turn each source's raw response into RawItems. Pure functions: easy to test."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html import unescape


@dataclass(frozen=True)
class RawItem:
    title: str
    url: str | None
    published_at: datetime
    author: str | None = None
    coins: tuple[str, ...] = ()


def _dt(raw: str | None) -> datetime:
    if not raw:
        return datetime.now(UTC)
    raw = raw.strip()
    try:
        d = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return datetime.now(UTC)
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def _ms(v) -> datetime:
    return datetime.fromtimestamp(int(v) / 1000, tz=UTC)


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", text or ""))).strip()


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def rss(text: str) -> list[RawItem]:
    """RSS 2.0 and Atom (Reddit, Google News, most newsrooms)."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return []
    out = []
    for el in root.iter():
        if _local(el.tag) not in ("item", "entry"):
            continue
        fields = {_local(c.tag): c for c in el}
        title = _clean(fields["title"].text if "title" in fields else "")
        if not title:
            continue
        link = fields.get("link")
        url = None
        if link is not None:
            url = (link.text or "").strip() or link.get("href")
        date = next((fields[k].text for k in ("pubDate", "published", "updated", "date") if k in fields), None)
        author = None
        if "author" in fields:
            a = fields["author"]
            author = _clean(a.text or "") or next((_clean(c.text or "") for c in a if _local(c.tag) == "name"), None)
        out.append(RawItem(title, url, _dt(date), author or None))
    return out


def bybit_announcements(payload: dict) -> list[RawItem]:
    rows = (payload.get("result") or {}).get("list") or []
    return [RawItem(_clean(r.get("title", "")), r.get("url"), _ms(r.get("publishTime") or r.get("dateTimestamp") or 0)) for r in rows if r.get("title")]


def binance_announcements(payload: dict) -> list[RawItem]:
    out = []
    for cat in (payload.get("data") or {}).get("catalogs") or []:
        for a in cat.get("articles") or []:
            code = a.get("code")
            url = f"https://www.binance.com/en/support/announcement/{code}" if code else None
            out.append(RawItem(_clean(a.get("title", "")), url, _ms(a.get("releaseDate") or 0)))
    return out


def bluesky(payload: dict) -> list[RawItem]:
    out = []
    for entry in payload.get("feed") or []:
        if entry.get("reason"):  # a repost, not the account's own post
            continue
        post = entry.get("post") or {}
        rec = post.get("record") or {}
        text = _clean(rec.get("text", ""))
        if not text:
            continue
        handle = (post.get("author") or {}).get("handle")
        rkey = (post.get("uri") or "").rsplit("/", 1)[-1]
        url = f"https://bsky.app/profile/{handle}/post/{rkey}" if handle and rkey else None
        out.append(RawItem(text[:280], url, _dt(rec.get("createdAt")), handle))
    return out


def x_search(payload: dict) -> list[RawItem]:
    users = {u["id"]: u.get("username") for u in (payload.get("includes") or {}).get("users", [])}
    out = []
    for t in payload.get("data") or []:
        name = users.get(t.get("author_id"))
        url = f"https://x.com/{name}/status/{t['id']}" if name else None
        out.append(RawItem(_clean(t.get("text", ""))[:280], url, _dt(t.get("created_at")), name))
    return out


def cryptopanic(payload: dict) -> list[RawItem]:
    out = []
    for p in payload.get("results") or []:
        coins = tuple(c.get("code", "").upper() for c in (p.get("instruments") or p.get("currencies") or []) if c.get("code"))
        out.append(RawItem(_clean(p.get("title", "")), p.get("url") or p.get("original_url"), _dt(p.get("published_at")), None, coins))
    return out


PARSERS = {
    "rss": rss,
    "bybit_announcements": bybit_announcements,
    "binance_announcements": binance_announcements,
    "bluesky": bluesky,
    "x_search": x_search,
    "cryptopanic": cryptopanic,
}
