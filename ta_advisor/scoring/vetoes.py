"""Hard stops (spec 4.3): any active veto means no signal, with the reason shown."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from ..models import Candle, Headline, MacroEvent
from ..risk.sizing import SizePlan

INTERVAL_MINUTES = {
    "1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "2h": 120, "4h": 240,
    "6h": 360, "8h": 480, "12h": 720, "1d": 1440, "3d": 4320, "1w": 10080,
}


@dataclass(frozen=True)
class Veto:
    code: str
    reason: str


def macro_event(events: Sequence[MacroEvent], now: datetime, hours: float) -> Veto | None:
    for e in sorted(events, key=lambda e: e.at):
        delta = (e.at - now).total_seconds() / 3600
        if e.impact == "high" and 0 <= delta <= hours:
            return Veto("macro_event", f"{e.name} in {delta * 60:.0f} min: no new entries until it passes")
    return None


def coin_shock(shocks: Sequence[Headline]) -> Veto | None:
    if shocks:
        return Veto("coin_shock", f"Negative coin-specific news: \"{shocks[0].title}\" ({shocks[0].source})")
    return None


def sizing(plan: SizePlan | None, accepted_high_risk: bool) -> list[Veto]:
    if plan is None:
        return []
    out = []
    if not plan.checks["liquidation_beyond_stop"]:
        out.append(Veto("liquidation_before_stop", "Liquidation price would be hit before the stop"))
    if not plan.checks["risk_within_cap"] and not accepted_high_risk:
        out.append(Veto("stop_too_wide", f"Smallest legal size risks {plan.actual_risk_pct:.1f}% of the account, above the cap"))
    if not plan.checks["margin_within_balance"]:
        out.append(Veto("insufficient_margin", "Margin needed is larger than the balance"))
    return out


def stale_data(candles: Sequence[Candle], interval: str, now: datetime, grace_minutes: float) -> Veto | None:
    if not candles:
        return Veto("no_data", "No candle data")
    minutes = INTERVAL_MINUTES.get(interval)
    if minutes is None:
        return None
    expected_close = candles[-1].open_time + timedelta(minutes=minutes)
    if now - expected_close > timedelta(minutes=minutes + grace_minutes):
        return Veto("stale_data", f"Latest {interval} candle is out of date: the data feed may be down")
    return None


def cooldown(consecutive_losses: int, limit: int = 3) -> Veto | None:
    if consecutive_losses >= limit:
        return Veto("cooldown", f"{consecutive_losses} losing ideas in a row: cool-down, no new signals today")
    return None
