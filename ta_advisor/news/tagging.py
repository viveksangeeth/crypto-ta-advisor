"""Tag each headline with the coins it is about, what kind of event it is,
and how much it is likely to move the market."""

from __future__ import annotations

import re

from ..engines.sentiment import COIN_ALIASES, MARKET

# Extra coins worth recognising by name. Symbols alone (e.g. "SOL") are also matched.
NAMES = {
    **COIN_ALIASES,
    "LINK": ("chainlink",), "DOT": ("polkadot",), "LTC": ("litecoin",), "TON": ("toncoin",),
    "SUI": ("sui network",), "APT": ("aptos",), "ARB": ("arbitrum",), "OP": ("optimism",),
    "NEAR": ("near protocol",), "TRX": ("tron",), "SHIB": ("shiba inu",), "PEPE": ("pepe",),
    "USDT": ("tether",), "USDC": ("circle", "usdc"),
}
# Symbols that are also common English words: only tagged as $CASHTAG or by name.
AMBIGUOUS = {"OP", "NEAR", "LINK", "DOT", "TON", "SUI", "APT", "ARB", "PEPE"}

MARKET_WORDS = (
    "federal reserve", "fed ", "fomc", "powell", "cpi", "inflation", "interest rate", "rate cut",
    "rate hike", "jobs report", "nonfarm", "payrolls", "treasury", "tariff", "recession", "sec ",
    "securities and exchange commission", "cftc", "crypto market", "stablecoin bill", "market structure bill",
)

CATEGORIES = {
    "security": ("hack", "hacked", "exploit", "exploited", "drained", "breach", "stolen", "attack"),
    "regulation": ("sec", "cftc", "lawsuit", "sues", "charged", "regulator", "ban", "bill", "law", "court", "enforcement"),
    "etf": ("etf", "etfs", "inflows", "outflows"),
    "listing": ("listing", "lists", "will list", "delist", "delisting", "launchpool", "perpetual contract"),
    "macro": ("fed", "fomc", "cpi", "inflation", "rate", "rates", "payrolls", "tariff", "treasury", "recession"),
    "outage": ("outage", "halted", "halts", "downtime", "degraded", "maintenance"),
    "corporate": ("acquire", "acquires", "acquisition", "partnership", "raises", "funding round", "treasury company"),
    "whale": ("whale", "transferred", "moved", "dormant"),
}

HIGH_IMPACT = (
    "hack", "hacked", "exploit", "drained", "delist", "etf approv", "approves", "rejects", "sues", "charged",
    "bankrupt", "insolvent", "halt", "outage", "rate cut", "rate hike", "fomc", "cpi", "emergency", "ban",
    "will list", "launchpool", "liquidated", "depeg", "seized", "arrested",
)
MEDIUM_IMPACT = ("etf", "inflows", "outflows", "partnership", "upgrade", "mainnet", "lawsuit", "whale", "listing", "unlock")


def tag_coins(text: str) -> tuple[str, ...]:
    found: list[str] = []
    low = f" {text.lower()} "
    for sym in re.findall(r"\$([A-Za-z]{2,6})\b", text):
        found.append(sym.upper())
    for sym, names in NAMES.items():
        if sym in found:
            continue
        if any(re.search(rf"\b{re.escape(n)}\b", low) for n in names):
            found.append(sym)
        elif sym not in AMBIGUOUS and re.search(rf"\b{sym}\b", text):
            found.append(sym)
    if any(w in low for w in MARKET_WORDS):
        found.append(MARKET)
    return tuple(dict.fromkeys(found))


def categories(text: str) -> tuple[str, ...]:
    words = set(re.findall(r"[a-z]+", text.lower()))
    low = text.lower()
    return tuple(cat for cat, keys in CATEGORIES.items() if any((k in words) if " " not in k else (k in low) for k in keys))


def impact(text: str, trust: float) -> str:
    low = text.lower()
    if any(k in low for k in HIGH_IMPACT):
        return "high" if trust >= 0.5 else "medium"
    if any(k in low for k in MEDIUM_IMPACT):
        return "medium"
    return "low"
