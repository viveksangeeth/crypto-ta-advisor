"""Sentiment engine: classify headlines and weigh them by source and age.

The default classifier is a small, transparent keyword model so the service
runs with zero downloads. Swap in FinBERT/CryptoBERT (or an LLM) by passing
any object with a ``classify(text) -> (label, confidence)`` method.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from ..models import Direction, Evidence, Headline, utcnow

BULLISH = {
    "approve", "approves", "approved", "approval", "etf inflow", "inflows", "partnership", "listing", "lists",
    "upgrade", "launch", "launches", "surge", "surges", "rally", "rallies", "record high", "adoption",
    "accumulate", "accumulating", "buyback", "bullish", "integrates", "breakout", "rebound", "rebounds",
    "rate cut", "cuts rates", "dovish", "greenlights", "wins",
}
BEARISH = {
    "hack", "hacked", "exploit", "exploited", "drain", "drained", "delist", "delisting", "lawsuit",
    "sues", "sued", "ban", "bans", "outage", "halt", "halted", "crash", "crashes", "plunge", "plunges",
    "liquidation", "outflow", "outflows", "bearish", "selloff", "sell-off", "dump", "investigation",
    "charged", "insolvent", "bankrupt", "fraud", "rug",
    "rate hike", "raises rates", "hawkish", "tariff", "tariffs", "sanctions", "enforcement",
}
# Coin-specific shocks that veto new entries (spec 4.3).
SHOCKS = {
    "hack", "hacked", "exploit", "exploited", "drained", "delist", "delisting", "outage", "halted",
    "sues", "sued", "charged", "insolvent", "bankrupt", "rug",
}

DEFAULT_SOURCE_WEIGHTS = {
    "coindesk": 1.0, "cointelegraph": 0.9, "the block": 1.0, "theblock": 1.0, "decrypt": 0.85,
    "bitcoin magazine": 0.8, "cryptopanic": 0.7, "exchange": 1.2, "official": 1.2,
}


class Classifier(Protocol):
    def classify(self, text: str) -> tuple[str, float]: ...


class KeywordClassifier:
    """Transparent lexicon classifier: bullish / bearish / neutral + confidence."""

    def classify(self, text: str) -> tuple[str, float]:
        t = text.lower()
        words = set(re.findall(r"[a-z][a-z\-]+", t))
        bull = sum(1 for k in BULLISH if (k in words if " " not in k else k in t))
        bear = sum(1 for k in BEARISH if (k in words if " " not in k else k in t))
        if bull == bear:
            return "neutral", 0.5
        label = "bullish" if bull > bear else "bearish"
        conf = min(0.95, 0.55 + 0.15 * abs(bull - bear))
        return label, conf


def is_shock(text: str) -> bool:
    words = set(re.findall(r"[a-z][a-z\-]+", text.lower()))
    return bool(words & SHOCKS)


MARKET = "MARKET"  # tag for market-wide news (Fed, SEC, macro) that moves every coin
MARKET_WEIGHT = 0.5


def _mentions(h: Headline, coin: str, aliases: Sequence[str], include_market: bool = True) -> bool:
    if include_market and MARKET in h.coins:
        return True
    if coin.upper() in (c.upper() for c in h.coins):
        return True
    t = f" {h.title.lower()} "
    return any(re.search(rf"\b{re.escape(a.lower())}\b", t) for a in (coin, *aliases))


COIN_ALIASES = {
    "BTC": ("bitcoin",), "ETH": ("ethereum", "ether"), "SOL": ("solana",), "XRP": ("ripple",),
    "BNB": ("binance coin",), "DOGE": ("dogecoin",), "ADA": ("cardano",), "AVAX": ("avalanche",),
}


def score(
    headlines: Sequence[Headline],
    coin: str,
    direction: Direction,
    now: datetime | None = None,
    half_life_hours: float = 6.0,
    window_hours: float = 24.0,
    classifier: Classifier | None = None,
    source_weights: dict[str, float] | None = None,
) -> tuple[float, list[Evidence]]:
    """Returns (score 0-100, evidence)."""
    now = now or utcnow()
    clf = classifier or KeywordClassifier()
    weights = {**DEFAULT_SOURCE_WEIGHTS, **(source_weights or {})}
    aliases = COIN_ALIASES.get(coin.upper(), ())
    total = weight_sum = 0.0
    ev: list[Evidence] = []
    relevant = 0
    for h in headlines:
        age_h = (now - h.published_at).total_seconds() / 3600
        if age_h < 0 or age_h > window_hours or not _mentions(h, coin, aliases):
            continue
        relevant += 1
        label, conf = clf.classify(h.title)
        polarity = {"bullish": 1, "bearish": -1}.get(label, 0) * conf
        decay = math.pow(0.5, age_h / half_life_hours)
        trust = h.trust if h.trust is not None else weights.get(h.source.lower(), 0.7)
        corroboration = min(1.5, 1 + 0.25 * max(0, len(h.sources) - 1))
        scope = MARKET_WEIGHT if MARKET in h.coins and coin.upper() not in h.coins else 1.0
        w = trust * corroboration * scope * decay
        total += polarity * w
        weight_sum += w
        if label != "neutral" and len(ev) < 5:
            ev.append(Evidence("headline", round(polarity * direction.sign * 10, 1), 0, f"{label.title()} ({age_h:.0f}h ago, {h.source}): {h.title}"))

    if weight_sum == 0:
        msg = f"No {coin.upper()} headlines in the last {window_hours:.0f}h" if relevant == 0 else "Headlines are neutral"
        return 50.0, [Evidence("headline", 0, 0, msg)]
    mean = total / weight_sum  # -1 .. 1
    s = 50 + 50 * mean * direction.sign
    return max(0.0, min(100.0, s)), ev


def shocks(
    headlines: Sequence[Headline],
    coin: str,
    now: datetime | None = None,
    window_hours: float = 12.0,
    min_trust: float = 0.5,
) -> list[Headline]:
    """Coin-specific shock headlines that should veto new entries.

    Low-trust items (e.g. a single Reddit post) only count once a second
    source reports the same story, so one rumour can't block a plan.
    """
    now = now or utcnow()
    aliases = COIN_ALIASES.get(coin.upper(), ())
    out = []
    for h in headlines:
        if not 0 <= (now - h.published_at).total_seconds() / 3600 <= window_hours:
            continue
        if not _mentions(h, coin, aliases, include_market=False) or not is_shock(h.title):
            continue
        trust = h.trust if h.trust is not None else DEFAULT_SOURCE_WEIGHTS.get(h.source.lower(), 0.7)
        if trust >= min_trust or len(h.sources) >= 2:
            out.append(h)
    return out
