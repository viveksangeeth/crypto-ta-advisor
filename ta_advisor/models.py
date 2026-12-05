"""Core data types shared by every module.

Everything is a plain dataclass so engines stay easy to test and the
data layer can be swapped without touching analysis or scoring.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum


class Direction(StrEnum):
    LONG = "long"
    SHORT = "short"

    @property
    def sign(self) -> int:
        return 1 if self is Direction.LONG else -1

    @property
    def opposite(self) -> Direction:
        return Direction.SHORT if self is Direction.LONG else Direction.LONG


@dataclass(frozen=True)
class Candle:
    open_time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float

    @property
    def body(self) -> float:
        return abs(self.close - self.open)

    @property
    def range(self) -> float:
        return self.high - self.low

    @property
    def lower_wick(self) -> float:
        return min(self.open, self.close) - self.low

    @property
    def upper_wick(self) -> float:
        return self.high - max(self.open, self.close)


@dataclass(frozen=True)
class Channel:
    """A support/resistance zone built from clustered pivots."""

    low: float
    high: float
    strength: int
    pivots: int

    @property
    def mid(self) -> float:
        return (self.low + self.high) / 2

    def contains(self, price: float, tolerance: float = 0.0) -> bool:
        return self.low - tolerance <= price <= self.high + tolerance


@dataclass(frozen=True)
class Swing:
    """The last meaningful move: used for Fibonacci levels and invalidation."""

    high: float
    low: float
    high_index: int
    low_index: int

    @property
    def is_down_move(self) -> bool:
        # High printed before the low: the market fell from high to low.
        return self.high_index < self.low_index

    @property
    def size(self) -> float:
        return self.high - self.low


@dataclass
class DerivativesSnapshot:
    """Positioning data for one perpetual contract."""

    funding_rate: float | None = None          # e.g. -0.0001 = -0.01% per 8h
    open_interest_change_pct: float | None = None  # over the lookback, e.g. +3.2
    price_change_pct: float | None = None      # same lookback as OI
    long_short_ratio: float | None = None
    long_liquidations_usd: float | None = None   # recently flushed longs
    short_liquidations_usd: float | None = None  # recently flushed shorts
    liquidation_clusters: list[LiquidationCluster] = field(default_factory=list)
    as_of: datetime | None = None


@dataclass(frozen=True)
class LiquidationCluster:
    price: float
    side: str  # "short" (shorts get liquidated above price) or "long"
    notional_usd: float


@dataclass(frozen=True)
class Headline:
    title: str
    source: str
    published_at: datetime
    coins: tuple[str, ...] = ()
    url: str | None = None
    trust: float | None = None      # source reliability weight (see ta_advisor/news/sources.py)
    sources: tuple[str, ...] = ()   # every outlet that reported the same story


@dataclass(frozen=True)
class MacroEvent:
    name: str
    at: datetime
    impact: str = "high"  # low / medium / high


@dataclass
class RegimeInputs:
    fear_greed: int | None = None
    btc_price: float | None = None
    btc_sma200: float | None = None
    btc_dominance_change_pct: float | None = None  # over ~7 days
    macro_events: list[MacroEvent] = field(default_factory=list)


@dataclass(frozen=True)
class SymbolFilters:
    """Exchange trading rules for one symbol (read live, never hard-coded)."""

    min_notional: float = 5.0
    min_qty: float = 0.0
    step_size: float = 0.0
    tick_size: float = 0.0
    maintenance_margin_rate: float = 0.005


@dataclass(frozen=True)
class Evidence:
    """One piece of reasoning from an analysis method.

    points / max_points is the contribution to a component score.
    reason is the plain-English sentence shown on the signal card.
    """

    method: str
    points: float
    max_points: float
    reason: str
    data: dict = field(default_factory=dict)


def utcnow() -> datetime:
    return datetime.now(UTC)
