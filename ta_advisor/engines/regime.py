"""Regime engine: what is the whole market doing? (spec 4.1)"""

from __future__ import annotations

from datetime import datetime

from ..models import Direction, Evidence, RegimeInputs, utcnow


def fear_greed_label(v: int) -> str:
    if v <= 24:
        return "Extreme Fear"
    if v <= 44:
        return "Fear"
    if v <= 55:
        return "Neutral"
    if v <= 74:
        return "Greed"
    return "Extreme Greed"


def score(inp: RegimeInputs | None, direction: Direction, coin: str, now: datetime | None = None) -> tuple[float, list[Evidence]]:
    if inp is None:
        return 50.0, [Evidence("regime", 0, 0, "No regime data: neutral")]
    now = now or utcnow()
    s = 50.0
    ev: list[Evidence] = []
    long = direction is Direction.LONG

    def add(points: float, reason: str, rule: str):
        nonlocal s
        s += points
        ev.append(Evidence(rule, points, 0, reason))

    fg = inp.fear_greed
    if fg is not None:
        label = fear_greed_label(fg)
        if fg <= 24:
            add(20 if long else -10, f"Fear & Greed {fg} ({label}): {'supports capitulation longs' if long else 'late to short'}", "fear_greed")
        elif fg >= 75:
            add(-20 if long else 15, f"Fear & Greed {fg} ({label}): {'new longs are late' if long else 'euphoria favours shorts'}", "fear_greed")
        else:
            ev.append(Evidence("fear_greed", 0, 0, f"Fear & Greed {fg} ({label})"))

    if inp.btc_price and inp.btc_sma200:
        up = inp.btc_price > inp.btc_sma200
        if up == long:
            add(10, f"BTC {'above' if up else 'below'} its SMA 200: tide is with us", "btc_trend")
        else:
            add(-10, f"BTC {'above' if up else 'below'} its SMA 200: tide is against us", "btc_trend")

    dom = inp.btc_dominance_change_pct
    if dom is not None and coin.upper() != "BTC":
        if dom >= 2 and long:
            add(-10, f"BTC dominance +{dom:.1f}%: alts tend to lag", "dominance")
        elif dom <= -2 and long:
            add(8, f"BTC dominance {dom:.1f}%: money rotating into alts", "dominance")

    soon = [e for e in inp.macro_events if 0 <= (e.at - now).total_seconds() / 3600 <= 24 and e.impact == "high"]
    if soon:
        nxt = min(soon, key=lambda e: e.at)
        hours = (nxt.at - now).total_seconds() / 3600
        add(-5, f"{nxt.name} in {hours:.1f}h: expect volatility", "macro")

    return max(0.0, min(100.0, s)), ev
