"""Built-in chart methods, encoding the author's own process (spec 04 and 06).

Weights add up to 100, so on their own they read as a 0-100 technicals score.
Every method is direction-aware: written for a long and mirrored for a short.
"""

from __future__ import annotations

from ..engines import fib
from ..engines.indicators import pivot_highs, pivot_lows, sma
from ..engines.ta import ChartContext
from .registry import chart_method


@chart_method("sr_retest", weight=25, description="Price is retesting a tested S/R channel")
def sr_retest(ctx: ChartContext):
    zone = ctx.plan.zone
    tol = max(ctx.price * 0.003, (ctx.atr or 0) * 0.25)
    strength_bonus = min(zone.pivots, 4) / 4  # 1 pivot = weak, 4+ = well tested
    if zone.contains(ctx.price, tol):
        pts = 15 + 10 * strength_bonus
        return ctx.evidence(pts, f"Retesting S/R channel {zone.low:g}-{zone.high:g} ({zone.pivots} pivots)", channel=[zone.low, zone.high])
    dist = abs(ctx.price - zone.mid) / ctx.price * 100
    if dist <= 3:
        return ctx.evidence(8 * strength_bonus + 2, f"{dist:.1f}% from S/R channel {zone.low:g}-{zone.high:g}: wait for the retest")
    return ctx.evidence(0, f"Price is {dist:.1f}% away from the nearest channel")


@chart_method("fib_confluence", weight=10, description="Entry zone lines up with a key Fibonacci level")
def fib_confluence(ctx: ChartContext):
    if not ctx.swing:
        return None
    zone = ctx.plan.zone
    tol = max(ctx.price * 0.004, (ctx.atr or 0) * 0.3)
    for name, level in fib.pullback_levels(ctx.swing).items():
        if name in ("0.5", "0.618", "0.786") and zone.contains(level, tol):
            return ctx.evidence(10, f"Entry zone sits on the Fib {name} ({level:.4g}) of the last swing")
    # A retest right above a capitulation low is confluence with the swing extreme itself.
    extreme = ctx.swing.low if ctx.is_long else ctx.swing.high
    if abs(zone.mid - extreme) / zone.mid <= 0.10:
        return ctx.evidence(5, f"Zone is close to the swing {'low' if ctx.is_long else 'high'} {extreme:g}")
    return ctx.evidence(0, "No Fibonacci confluence at the entry zone")


@chart_method("wick_rejection", weight=15, description="Long wicks defending the level, or a swept low reclaimed")
def wick_rejection(ctx: ChartContext):
    zone = ctx.plan.zone
    hits = []
    for c in ctx.recent:
        wick = c.lower_wick if ctx.is_long else c.upper_wick
        pierced = c.low <= zone.high if ctx.is_long else c.high >= zone.low
        if pierced and c.range > 0 and wick >= max(c.body * 1.5, c.range * 0.45):
            hits.append(c)
    swept = any((c.low < zone.low and c.close > zone.low) if ctx.is_long else (c.high > zone.high and c.close < zone.high) for c in ctx.recent)
    side = "lower" if ctx.is_long else "upper"
    if len(hits) >= 2:
        return ctx.evidence(15, f"{len(hits)} long {side} wicks defended the zone in the last {len(ctx.recent)} bars")
    if hits or swept:
        msg = f"Long {side} wick at the zone" if hits else "Swept beyond the zone and reclaimed it"
        return ctx.evidence(9, msg)
    return ctx.evidence(0, f"No {side}-wick rejection yet")


@chart_method("volume_confirmation", weight=15, description="Above-average volume on the reaction")
def volume_confirmation(ctx: ChartContext):
    vols = ctx.volumes
    avg = sma(vols[:-len(ctx.recent)] or vols, 20)
    if not avg:
        return None
    peak = max(c.volume for c in ctx.recent)
    ratio = peak / avg
    if ratio >= 1.8:
        return ctx.evidence(15, f"Reaction volume {ratio:.1f}x the 20-bar average")
    if ratio >= 1.3:
        return ctx.evidence(8, f"Reaction volume {ratio:.1f}x average: moderate")
    return ctx.evidence(0, f"Volume only {ratio:.1f}x average: no confirmation")


@chart_method("trend_alignment", weight=10, description="Higher-timeframe trend vs SMA 50/200")
def trend_alignment(ctx: ChartContext):
    closes = [c.close for c in ctx.trend_candles()]
    s50, s200 = sma(closes, 50), sma(closes, 200)
    price = closes[-1]
    if s50 is None:
        return ctx.evidence(5, "Not enough history for SMA 50: trend unknown")
    sign = 1 if ctx.is_long else -1
    above50 = (price - s50) * sign > 0
    above200 = s200 is None or (price - s200) * sign > 0
    word = "above" if ctx.is_long else "below"
    if above50 and above200:
        return ctx.evidence(10, f"Trend aligned: price {word} SMA 50{'/200' if s200 else ''}")
    if above50 or above200:
        return ctx.evidence(5, "Mixed trend: price between SMA 50 and SMA 200")
    return ctx.evidence(0, "Fighting the trend: counter-trend setup, size down")


@chart_method("rsi_divergence", weight=10, description="RSI divergence on the last two pivots")
def rsi_divergence(ctx: ChartContext):
    rsi = ctx.rsi()
    period = 5
    if ctx.is_long:
        lows = [c.low for c in ctx.candles]
        piv = pivot_lows(lows, period)
        # Include the current bar region as a candidate pivot.
        piv = piv + [len(lows) - 1 - min(range(period), key=lambda i: lows[-1 - i])]
        if len(piv) >= 2:
            a, b = piv[-2], piv[-1]
            if rsi[a] and rsi[b] and lows[b] < lows[a] and rsi[b] > rsi[a]:
                return ctx.evidence(10, f"Bullish RSI divergence: lower low, higher RSI ({rsi[a]:.0f} -> {rsi[b]:.0f})")
            if rsi[b] and rsi[b] < 30:
                return ctx.evidence(4, f"RSI oversold at {rsi[b]:.0f}")
    else:
        highs = [c.high for c in ctx.candles]
        piv = pivot_highs(highs, period)
        piv = piv + [len(highs) - 1 - max(range(period), key=lambda i: highs[-1 - i])]
        if len(piv) >= 2:
            a, b = piv[-2], piv[-1]
            if rsi[a] and rsi[b] and highs[b] > highs[a] and rsi[b] < rsi[a]:
                return ctx.evidence(10, f"Bearish RSI divergence: higher high, lower RSI ({rsi[a]:.0f} -> {rsi[b]:.0f})")
            if rsi[b] and rsi[b] > 70:
                return ctx.evidence(4, f"RSI overbought at {rsi[b]:.0f}")
    return ctx.evidence(0, "No RSI divergence")


@chart_method("room_to_target", weight=15, description="Room to the first target is at least 2x the stop distance")
def room_to_target(ctx: ChartContext):
    rr = ctx.plan.reward_risk()
    if not rr:
        return None
    first = rr[0]
    if first >= 1.95:  # 2.0R measured from the mid-entry, with rounding slack
        return ctx.evidence(15, f"First target is {first:.1f}R away")
    if first >= 1.0:
        return ctx.evidence(7, f"First target only {first:.1f}R away")
    return ctx.evidence(0, f"First target {first:.1f}R: not worth the risk")
