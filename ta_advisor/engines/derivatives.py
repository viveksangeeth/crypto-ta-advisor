"""Derivatives engine: is there 'fuel' for the move? (spec 4.1)

Starts neutral at 50 and adds or removes points for each rule, mirrored for
shorts. Missing data simply leaves the score closer to neutral.
"""

from __future__ import annotations

from ..models import DerivativesSnapshot, Direction, Evidence

EXTREME_FUNDING = 0.0005   # 0.05% per 8h
SLIGHT_FUNDING = 0.0001


def _fmt_usd(v: float) -> str:
    return f"${v / 1e6:.0f}M" if v >= 1e6 else f"${v / 1e3:.0f}K"


def score(snap: DerivativesSnapshot | None, direction: Direction, price: float) -> tuple[float, list[Evidence]]:
    if snap is None:
        return 50.0, [Evidence("derivatives", 0, 0, "No derivatives data: neutral")]
    s = 50.0
    ev: list[Evidence] = []
    sign = direction.sign
    crowd_side = "shorts" if direction is Direction.LONG else "longs"

    def add(points: float, reason: str, rule: str):
        nonlocal s
        s += points
        ev.append(Evidence(rule, points, 0, reason))

    f = snap.funding_rate
    if f is not None:
        # For a long, negative funding = shorts paying = crowded the other way (+).
        aligned = -f * sign
        if f * sign >= EXTREME_FUNDING:
            add(-15, f"Funding {f * 100:+.3f}%: {('longs' if sign > 0 else 'shorts')} crowded", "funding")
        elif aligned >= SLIGHT_FUNDING / 2:
            add(10, f"Funding {f * 100:+.3f}%: {crowd_side} paying", "funding")
        elif abs(f) < SLIGHT_FUNDING:
            add(4, f"Funding neutral ({f * 100:+.3f}%)", "funding")

    oi, pc = snap.open_interest_change_pct, snap.price_change_pct
    if oi is not None and pc is not None:
        if oi > 1 and pc * sign > 0:
            add(10, f"Open interest +{oi:.1f}% with price moving our way: new money behind the move", "oi")
        elif oi > 1 and pc * sign < 0:
            add(-10, f"Open interest +{oi:.1f}% while price moves against us", "oi")
        elif oi < -3 and pc * sign < 0:
            add(5, f"Open interest {oi:.1f}%: positions flushed, selling may be exhausted", "oi")

    against = [c for c in snap.liquidation_clusters if (c.side == "short") == (direction is Direction.LONG)]
    ahead = [c for c in against if (c.price - price) * sign > 0]
    if ahead:
        big = max(ahead, key=lambda c: c.notional_usd)
        if big.notional_usd >= 10e6:
            add(12, f"{_fmt_usd(big.notional_usd)} of {big.side} liquidations clustered at {big.price:g}: squeeze fuel", "liq_clusters")

    flushed = snap.long_liquidations_usd if direction is Direction.LONG else snap.short_liquidations_usd
    if flushed and flushed >= 20e6:
        side = "long" if direction is Direction.LONG else "short"
        add(8, f"{_fmt_usd(flushed)} of {side} liquidations just flushed: forced sellers gone", "cascade")

    lsr = snap.long_short_ratio
    if lsr is not None:
        if (direction is Direction.LONG and lsr >= 2.5) or (direction is Direction.SHORT and lsr <= 0.6):
            add(-8, f"Long/short ratio {lsr:.2f}: crowd already on our side", "lsr")

    return max(0.0, min(100.0, s)), ev
