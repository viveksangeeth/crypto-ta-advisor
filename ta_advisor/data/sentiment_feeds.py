"""Free news and regime feeds: RSS headlines, CryptoPanic, Fear & Greed, CoinGecko.

Headlines only (title + link): respect each outlet's terms, no full-text
republishing.
"""

from __future__ import annotations

import asyncio
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

from ..models import Headline
from .base import DataSourceError, get_json, make_client

RSS_FEEDS = {
    "CoinDesk": "https://www.coindesk.com/arc/outboundfeeds/rss/",
    "Cointelegraph": "https://cointelegraph.com/rss",
    "Decrypt": "https://decrypt.co/feed",
    "The Block": "https://www.theblock.co/rss.xml",
    "Bitcoin Magazine": "https://bitcoinmagazine.com/.rss/full/",
}


def parse_rss(xml_text: str, source: str) -> list[Headline]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    out = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        if not title:
            continue
        raw_date = item.findtext("pubDate")
        try:
            published = parsedate_to_datetime(raw_date) if raw_date else datetime.now(UTC)
            if published.tzinfo is None:
                published = published.replace(tzinfo=UTC)
        except (TypeError, ValueError):
            published = datetime.now(UTC)
        out.append(Headline(title=title, source=source, published_at=published, url=item.findtext("link")))
    return out


def dedupe(headlines: list[Headline]) -> list[Headline]:
    """Drop the same story reported by several outlets (same first 8 words)."""
    seen: set[str] = set()
    out = []
    for h in sorted(headlines, key=lambda h: h.published_at, reverse=True):
        key = " ".join(h.title.lower().split()[:8])
        if key not in seen:
            seen.add(key)
            out.append(h)
    return out


async def fetch_rss(client: httpx.AsyncClient | None = None, feeds: dict[str, str] | None = None) -> list[Headline]:
    client = client or make_client()

    async def one(name: str, url: str) -> list[Headline]:
        try:
            r = await client.get(url, follow_redirects=True)
            r.raise_for_status()
            return parse_rss(r.text, name)
        except httpx.HTTPError:
            return []

    results = await asyncio.gather(*(one(n, u) for n, u in (feeds or RSS_FEEDS).items()))
    return dedupe([h for batch in results for h in batch])


async def fetch_cryptopanic(token: str, coin: str | None = None, client: httpx.AsyncClient | None = None) -> list[Headline]:
    client = client or make_client()
    params = {"auth_token": token, "public": "true"}
    if coin:
        params["currencies"] = coin.upper()
    data = await get_json(client, "https://cryptopanic.com/api/developer/v2/posts/", params)
    out = []
    for p in data.get("results", []):
        coins = tuple(c.get("code", "") for c in (p.get("instruments") or p.get("currencies") or []))
        published = datetime.fromisoformat(p["published_at"].replace("Z", "+00:00"))
        out.append(Headline(p.get("title", ""), "CryptoPanic", published, coins, p.get("url")))
    return out


async def fetch_fear_greed(client: httpx.AsyncClient | None = None) -> int:
    client = client or make_client()
    data = await get_json(client, "https://api.alternative.me/fng/", {"limit": 1})
    try:
        return int(data["data"][0]["value"])
    except (KeyError, IndexError, ValueError) as e:
        raise DataSourceError(f"fear & greed: {e}") from e


async def fetch_btc_dominance(client: httpx.AsyncClient | None = None) -> float:
    client = client or make_client()
    data = await get_json(client, "https://api.coingecko.com/api/v3/global")
    return float(data["data"]["market_cap_percentage"]["btc"])
