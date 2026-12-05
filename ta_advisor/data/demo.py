"""Offline demo data that recreates the worked SOL example (spec section 06).

Swing high 74.2 -> capitulation low 51.8, a bounce to 58.5, then a retest
of the 55.8-56.3 S/R channel with long lower wicks down to 53.8 on rising
volume. Used by tests and by `?source=demo`, so the API can be tried with no
network and no exchange access.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from ..models import (
    Candle,
    DerivativesSnapshot,
    Headline,
    LiquidationCluster,
    RegimeInputs,
    SymbolFilters,
)

# (bar index, close) turning points; candles are interpolated between them.
WAYPOINTS = [
    (0, 57.0), (12, 56.0), (24, 57.9), (36, 55.8), (48, 58.2), (60, 56.3),
    (80, 63.5), (92, 61.0), (130, 74.2), (150, 66.0), (162, 69.0), (185, 60.0),
    (197, 62.5), (212, 51.8), (226, 58.5), (246, 56.1),
]
# Final retest bars: (open, high, low, close, volume multiplier)
RETEST = [
    (56.1, 56.4, 54.0, 56.0, 1.6),
    (56.0, 56.3, 53.8, 56.2, 2.1),
    (56.2, 56.5, 54.2, 56.1, 1.4),
    (56.1, 56.6, 55.2, 56.3, 2.4),
]


def _closes() -> list[float]:
    closes: list[float] = []
    for (i0, p0), (i1, p1) in zip(WAYPOINTS, WAYPOINTS[1:], strict=False):
        for i in range(i0, i1):
            closes.append(p0 + (p1 - p0) * (i - i0) / (i1 - i0))
    closes.append(WAYPOINTS[-1][1])
    return closes


def sol_candles(end: datetime | None = None, interval_hours: int = 4) -> list[Candle]:
    closes = _closes()
    n = len(closes) + len(RETEST)
    if end is None:
        now = datetime.now(UTC)
        end = now.replace(minute=0, second=0, microsecond=0, hour=now.hour - now.hour % interval_hours)
    start = end - timedelta(hours=interval_hours * n)
    out: list[Candle] = []
    prev = closes[0]
    for i, c in enumerate(closes):
        o = prev
        # Gentle, deterministic volume wave; spikes on the crash.
        vol = 1_000_000 * (1 + 0.15 * ((i * 7) % 5) / 4)
        if 200 <= i <= 212:
            vol *= 2.5
        out.append(Candle(start + timedelta(hours=interval_hours * i), o, max(o, c), min(o, c), c, vol))
        prev = c
    for j, (o, h, low, c, m) in enumerate(RETEST):
        i = len(closes) + j
        out.append(Candle(start + timedelta(hours=interval_hours * i), o, h, low, c, 1_000_000 * m))
    return out


def sol_derivatives(now: datetime | None = None) -> DerivativesSnapshot:
    return DerivativesSnapshot(
        funding_rate=-0.0001,
        open_interest_change_pct=3.2,
        price_change_pct=0.8,
        long_short_ratio=1.1,
        long_liquidations_usd=120e6,
        short_liquidations_usd=4e6,
        liquidation_clusters=[LiquidationCluster(60.0, "short", 40e6), LiquidationCluster(50.5, "long", 18e6)],
        as_of=now,
    )


def sol_headlines(now: datetime | None = None) -> list[Headline]:
    now = now or datetime.now(UTC)
    return [
        Headline("Solana ETF sees steady inflows despite market crash", "CoinDesk", now - timedelta(hours=3), ("SOL",)),
        Headline("Bitcoin slides to $44K as liquidations sweep crypto market", "Cointelegraph", now - timedelta(hours=9), ("BTC",)),
        Headline("Solana validators ship client upgrade ahead of schedule", "The Block", now - timedelta(hours=14), ("SOL",)),
    ]


def sol_regime() -> RegimeInputs:
    return RegimeInputs(fear_greed=12, btc_price=44_500, btc_sma200=88_000, btc_dominance_change_pct=0.6)


SOL_FILTERS = SymbolFilters(min_notional=5.0, min_qty=0.01, step_size=0.01, tick_size=0.001, maintenance_margin_rate=0.005)


class DemoMarket:
    """MarketData implementation backed by the fixture above (any symbol)."""

    name = "demo"

    async def candles(self, symbol: str, interval: str, limit: int = 500) -> list[Candle]:
        return sol_candles()[-limit:]

    async def derivatives(self, symbol: str) -> DerivativesSnapshot:
        return sol_derivatives(datetime.now(UTC))

    async def filters(self, symbol: str) -> SymbolFilters:
        return SOL_FILTERS
