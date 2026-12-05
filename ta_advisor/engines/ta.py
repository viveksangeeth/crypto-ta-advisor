"""TA engine: turns candles into trade geometry plus scored evidence.

1. Build the levels a trader would mark by hand: S/R channels, the last
   swing, Fibonacci retracements, SMA 50/200.
2. Draft the plan geometry for one direction: entry zone at the channel,
   stop beyond the defending wicks, targets at Fibonacci retracements (or the
   next channels), invalidation at the swing extreme, a breakout trigger.
3. Run every active chart method against that context and total the points.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from ..config import LevelSettings
from ..models import Candle, Channel, Direction, Evidence, Swing
from . import fib
from .indicators import atr, rsi_series, sma
from .levels import last_swing, nearest_above, nearest_below, sr_channels


@dataclass
class PlanGeometry:
    direction: Direction
    entry_low: float
    entry_high: float
    stop: float
    targets: list[tuple[str, float]]
    invalidation: float
    alt_trigger: float | None
    zone: Channel

    @property
    def entry_mid(self) -> float:
        return (self.entry_low + self.entry_high) / 2

    @property
    def stop_distance(self) -> float:
        return abs(self.entry_mid - self.stop)

    def reward_risk(self) -> list[float]:
        if self.stop_distance == 0:
            return []
        return [abs(t - self.entry_mid) / self.stop_distance for _, t in self.targets]


@dataclass
class ChartContext:
    """Everything a chart method may look at."""

    candles: Sequence[Candle]
    direction: Direction
    channels: list[Channel]
    swing: Swing | None
    plan: PlanGeometry | None
    settings: LevelSettings
    htf_candles: Sequence[Candle] | None = None
    atr: float | None = None
    _current: str = field(default="", repr=False)

    # Convenience accessors used by most methods.
    @property
    def price(self) -> float:
        return self.candles[-1].close

    @property
    def closes(self) -> list[float]:
        return [c.close for c in self.candles]

    @property
    def volumes(self) -> list[float]:
        return [c.volume for c in self.candles]

    @property
    def recent(self) -> Sequence[Candle]:
        return self.candles[-self.settings.wick_lookback :]

    @property
    def is_long(self) -> bool:
        return self.direction is Direction.LONG

    def rsi(self, period: int = 14) -> list[float | None]:
        return rsi_series(self.closes, period)

    def trend_candles(self) -> Sequence[Candle]:
        return self.htf_candles if self.htf_candles else self.candles

    def evidence(self, points: float, reason: str, **data) -> Evidence:
        """Build Evidence for the method currently running."""
        from ..methods.registry import get_method

        spec = get_method(self._current)
        pts = max(0.0, min(points, spec.weight))
        return Evidence(spec.name, round(pts, 2), spec.weight, reason, data)


@dataclass
class TAResult:
    direction: Direction
    score: float
    evidence: list[Evidence]
    plan: PlanGeometry | None
    channels: list[Channel]
    swing: Swing | None
    sma50: float | None
    sma200: float | None


def _tolerance(price: float, atr_value: float | None) -> float:
    return max(price * 0.003, (atr_value or 0) * 0.25)


def draft_plan(
    candles: Sequence[Candle],
    direction: Direction,
    channels: list[Channel],
    swing: Swing | None,
    cfg: LevelSettings,
    atr_value: float | None,
) -> PlanGeometry | None:
    price = candles[-1].close
    tol = _tolerance(price, atr_value)
    recent = candles[-cfg.wick_lookback :]
    pad = (atr_value or price * 0.01) * 0.25

    if direction is Direction.LONG:
        zone = nearest_below(channels, price, tol)
        if zone is None:
            return None
        wick_low = min(c.low for c in recent)
        stop = min(zone.low, wick_low)
        if stop >= zone.low:  # no wick beyond the zone: give the level room
            stop = zone.low - pad
        stop *= 1 - cfg.stop_buffer_pct / 100
        if swing and swing.is_down_move and swing.high > zone.high:
            targets = [(f"Fib {r:g}", fib.retracement(swing.high, swing.low, r, direction)) for r in fib.TARGET_RATIOS]
        else:
            targets = [(f"S/R {c.low:g}", c.low) for c in channels if c.low > zone.high][:3]
        targets = [(n, t) for n, t in targets if t > zone.high]
        invalidation = min(stop, swing.low) if swing else stop
        breakout = nearest_above([c for c in channels if c.low > zone.high], zone.high, 0)
        alt = breakout.high if breakout else None
    else:
        zone = nearest_above(channels, price, tol)
        if zone is None:
            return None
        wick_high = max(c.high for c in recent)
        stop = max(zone.high, wick_high)
        if stop <= zone.high:
            stop = zone.high + pad
        stop *= 1 + cfg.stop_buffer_pct / 100
        if swing and not swing.is_down_move and swing.low < zone.low:
            targets = [(f"Fib {r:g}", fib.retracement(swing.high, swing.low, r, direction)) for r in fib.TARGET_RATIOS]
        else:
            targets = [(f"S/R {c.high:g}", c.high) for c in reversed(channels) if c.high < zone.low][:3]
        targets = [(n, t) for n, t in targets if t < zone.low]
        invalidation = max(stop, swing.high) if swing else stop
        breakdown = nearest_below([c for c in channels if c.high < zone.low], zone.low, 0)
        alt = breakdown.low if breakdown else None

    if not targets:
        return None
    return PlanGeometry(direction, zone.low, zone.high, stop, targets, invalidation, alt, zone)


def analyze(
    candles: Sequence[Candle],
    direction: Direction,
    cfg: LevelSettings | None = None,
    htf_candles: Sequence[Candle] | None = None,
    method_names: Iterable[str] | None = None,
) -> TAResult:
    from ..methods import registry  # local import keeps engines importable alone

    cfg = cfg or LevelSettings()
    channels = sr_channels(candles, cfg)
    swing = last_swing(candles, cfg.swing_lookback)
    atr_value = atr([c.high for c in candles], [c.low for c in candles], [c.close for c in candles])
    plan = draft_plan(candles, direction, channels, swing, cfg, atr_value)
    ctx = ChartContext(candles, direction, channels, swing, plan, cfg, htf_candles, atr_value)

    specs = registry.active_methods(method_names)
    evidence: list[Evidence] = []
    total_weight = sum(s.weight for s in specs) or 1.0
    for spec in specs:
        ctx._current = spec.name
        if plan is None:
            evidence.append(Evidence(spec.name, 0.0, spec.weight, "No tradable level nearby for this direction."))
            continue
        ev = spec.fn(ctx)
        evidence.append(ev or Evidence(spec.name, 0.0, spec.weight, "Not present."))

    score = 100 * sum(e.points for e in evidence) / total_weight
    closes = [c.close for c in (htf_candles or candles)]
    return TAResult(direction, round(score, 1), evidence, plan, channels, swing, sma(closes, 50), sma(closes, 200))
