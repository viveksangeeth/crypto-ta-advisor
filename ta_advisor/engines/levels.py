"""Support/resistance channels and swing detection.

Mirrors the logic of the popular "SRchannel" TradingView indicator that the
concept's author uses (pivot period 10, high/low source): pivots are found,
then clustered into channels no wider than a percentage of the recent range.
Channels touched by more pivots and more bars are stronger.
"""

from __future__ import annotations

from collections.abc import Sequence

from ..config import LevelSettings
from ..models import Candle, Channel, Swing
from .indicators import pivot_highs, pivot_lows


def sr_channels(candles: Sequence[Candle], cfg: LevelSettings | None = None) -> list[Channel]:
    cfg = cfg or LevelSettings()
    window = list(candles[-cfg.loopback :])
    if len(window) < cfg.pivot_period * 2 + 1:
        return []
    highs = [c.high for c in window]
    lows = [c.low for c in window]
    span = max(highs) - min(lows)
    width = span * cfg.channel_width_pct / 100

    pivots = sorted(
        [highs[i] for i in pivot_highs(highs, cfg.pivot_period)]
        + [lows[i] for i in pivot_lows(lows, cfg.pivot_period)]
    )
    if not pivots:
        return []

    candidates: list[Channel] = []
    for i, anchor in enumerate(pivots):
        members = [p for p in pivots[i:] if p - anchor <= width]
        lo, hi = members[0], members[-1]
        touches = sum(1 for c in window if c.low <= hi and c.high >= lo)
        strength = len(members) * 20 + touches
        candidates.append(Channel(low=lo, high=hi, strength=strength, pivots=len(members)))

    # Strongest first, skipping channels that overlap a stronger one.
    chosen: list[Channel] = []
    for ch in sorted(candidates, key=lambda c: (c.pivots, c.strength), reverse=True):
        if any(ch.low <= o.high and ch.high >= o.low for o in chosen):
            continue
        chosen.append(ch)
        if len(chosen) >= cfg.max_channels:
            break
    return sorted(chosen, key=lambda c: c.low)


def last_swing(candles: Sequence[Candle], lookback: int = 200) -> Swing | None:
    """Highest high in the lookback, and the extreme printed after it.

    If the high came first the swing is a down-move (high -> later low); if the
    low came first it is an up-move (low -> later high).
    """
    if len(candles) < 3:
        return None
    start = max(0, len(candles) - lookback)
    window = candles[start:]
    hi_i = max(range(len(window)), key=lambda i: window[i].high)
    lo_i = min(range(len(window)), key=lambda i: window[i].low)
    if hi_i < lo_i:
        # Down-move: use the lowest low *after* the high.
        lo_i = min(range(hi_i, len(window)), key=lambda i: window[i].low)
    else:
        hi_i = max(range(lo_i, len(window)), key=lambda i: window[i].high)
    return Swing(
        high=window[hi_i].high,
        low=window[lo_i].low,
        high_index=start + hi_i,
        low_index=start + lo_i,
    )


def nearest_below(channels: Sequence[Channel], price: float, tolerance: float) -> Channel | None:
    """Channel that contains price, or the closest one under it."""
    below = [c for c in channels if c.low - tolerance <= price]
    if not below:
        return None
    inside = [c for c in below if c.contains(price, tolerance)]
    return max(inside or below, key=lambda c: c.high)


def nearest_above(channels: Sequence[Channel], price: float, tolerance: float) -> Channel | None:
    above = [c for c in channels if c.high + tolerance >= price]
    if not above:
        return None
    inside = [c for c in above if c.contains(price, tolerance)]
    return min(inside or above, key=lambda c: c.low)
