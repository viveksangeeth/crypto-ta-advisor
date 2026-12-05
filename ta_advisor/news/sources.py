"""Where news comes from, and how much each source is trusted.

Trust is a weight used when scoring sentiment and deciding alerts:

  official   1.30  Exchanges' own announcements, regulators, the Federal Reserve
  media      0.75-1.00  Established crypto newsrooms with editors
  aggregator 0.60-0.70  Services that collect many outlets
  social     0.40-0.80  A curated list of accounts you choose (never a firehose)
  community  0.30  Reddit and similar: early but noisy

Low-trust items never veto a plan on their own: a second source has to
report the same story first (see engines/sentiment.py: shocks).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

OFFICIAL, MEDIA, AGGREGATOR, SOCIAL, COMMUNITY = "official", "media", "aggregator", "social", "community"


@dataclass(frozen=True)
class Source:
    name: str
    kind: str            # parser to use: rss | bybit_announcements | binance_announcements | bluesky | x_search | cryptopanic
    url: str
    tier: str
    trust: float
    poll_seconds: int = 120
    needs_key: str | None = None   # env var name if a key is required
    cost: str = "free"
    market_wide: bool = False      # tag every item as market-wide news (Fed, SEC)
    params: dict = field(default_factory=dict, hash=False, compare=False)


# Free, no key needed.
FREE_SOURCES: list[Source] = [
    # Official: first to know about listings, delistings, outages and policy.
    Source("Binance Announcements", "binance_announcements", "https://www.binance.com/bapi/composite/v1/public/cms/article/list/query", OFFICIAL, 1.3, 60),
    Source("Bybit Announcements", "bybit_announcements", "https://api.bybit.com/v5/announcements/index", OFFICIAL, 1.3, 60),
    Source("Federal Reserve", "rss", "https://www.federalreserve.gov/feeds/press_all.xml", OFFICIAL, 1.3, 300, market_wide=True),
    Source("SEC Press Releases", "rss", "https://www.sec.gov/news/pressreleases.rss", OFFICIAL, 1.3, 300, market_wide=True),
    # Established crypto newsrooms.
    Source("CoinDesk", "rss", "https://www.coindesk.com/arc/outboundfeeds/rss/", MEDIA, 1.0, 90),
    Source("The Block", "rss", "https://www.theblock.co/rss.xml", MEDIA, 1.0, 90),
    Source("Blockworks", "rss", "https://blockworks.co/feed", MEDIA, 0.95, 120),
    Source("Decrypt", "rss", "https://decrypt.co/feed", MEDIA, 0.85, 120),
    Source("Cointelegraph", "rss", "https://cointelegraph.com/rss", MEDIA, 0.85, 90),
    Source("CryptoSlate", "rss", "https://cryptoslate.com/feed/", MEDIA, 0.75, 180),
    Source("Bitcoin Magazine", "rss", "https://bitcoinmagazine.com/.rss/full/", MEDIA, 0.75, 180),
    # Aggregator.
    Source("Google News: crypto", "rss", "https://news.google.com/rss/search?q=crypto+OR+bitcoin+when:1h&hl=en-US&gl=US&ceid=US:en", AGGREGATOR, 0.6, 180),
    # Community: early but noisy.
    Source("r/CryptoCurrency", "rss", "https://www.reddit.com/r/CryptoCurrency/new/.rss", COMMUNITY, 0.3, 300),
]


def _accounts(env: str, default_trust: float) -> list[tuple[str, float]]:
    """Parse 'handle:trust,handle2' into [(handle, trust)]."""
    out = []
    for part in filter(None, (p.strip() for p in os.getenv(env, "").split(","))):
        handle, _, w = part.partition(":")
        out.append((handle.lstrip("@"), float(w) if w else default_trust))
    return out


def default_sources() -> list[Source]:
    """Free sources, plus keyed or curated ones when configured in the environment."""
    sources = list(FREE_SOURCES)
    disabled = {s.strip().lower() for s in os.getenv("TA_NEWS_DISABLE", "").split(",") if s.strip()}

    if token := os.getenv("CRYPTOPANIC_TOKEN"):
        sources.append(Source("CryptoPanic", "cryptopanic", "https://cryptopanic.com/api/developer/v2/posts/", AGGREGATOR, 0.7, 120,
                              needs_key="CRYPTOPANIC_TOKEN", cost="free developer key", params={"token": token}))

    # Bluesky: public API, free, no key. Pick accounts with TA_BLUESKY_ACCOUNTS.
    for handle, trust in _accounts("TA_BLUESKY_ACCOUNTS", 0.6):
        sources.append(Source(f"Bluesky @{handle}", "bluesky", "https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed",
                              SOCIAL, trust, 120, params={"actor": handle}))

    # X (Twitter): official API is pay-per-use, so it is off unless you add a token.
    x_accounts = _accounts("TA_X_ACCOUNTS", 0.6)
    if (token := os.getenv("X_BEARER_TOKEN")) and x_accounts:
        sources.append(Source("X curated list", "x_search", "https://api.x.com/2/tweets/search/recent", SOCIAL,
                              max(t for _, t in x_accounts), int(os.getenv("TA_X_POLL_SECONDS", "300")),
                              needs_key="X_BEARER_TOKEN", cost="paid: about $0.005 per post read",
                              params={"token": token, "accounts": dict(x_accounts)}))

    # Your own extra RSS feeds: TA_NEWS_EXTRA_RSS="Name|url|trust,Name2|url2"
    for part in filter(None, (p.strip() for p in os.getenv("TA_NEWS_EXTRA_RSS", "").split(","))):
        name, url, *w = part.split("|")
        sources.append(Source(name, "rss", url, MEDIA, float(w[0]) if w else 0.7, 180))

    return [s for s in sources if s.name.lower() not in disabled]


# Known options that are NOT built in, with why. Shown by GET /v1/news/sources.
NOT_INCLUDED = [
    {"name": "X (Twitter) firehose", "why": "Paid per post and very noisy. Use a curated list with X_BEARER_TOKEN instead."},
    {"name": "Unofficial X scrapers", "why": "Break X's terms and disappear without notice."},
    {"name": "Telegram channels", "why": "No official read API for public channels; scraping is fragile."},
    {"name": "LunarCrush", "why": "Good pre-computed social metrics but paid (from about $90/month). Planned upgrade."},
    {"name": "CoinGlass", "why": "Aggregated liquidations, paid (from $29/month). Planned for the derivatives engine."},
]
