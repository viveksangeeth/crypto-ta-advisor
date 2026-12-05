"""Fibonacci retracements."""

from __future__ import annotations

from ..models import Direction, Swing

RETRACEMENTS = (0.236, 0.382, 0.5, 0.618, 0.786)
TARGET_RATIOS = (0.382, 0.5, 0.618)


def retracement(high: float, low: float, ratio: float, direction: Direction) -> float:
    """Price at a retracement ratio of the high-low range.

    For a long after a down-move the bounce targets are measured up from the
    low (low + r x range). For a short after an up-move they are measured
    down from the high.
    """
    rng = high - low
    return low + ratio * rng if direction is Direction.LONG else high - ratio * rng


def levels(swing: Swing, direction: Direction, ratios=RETRACEMENTS) -> dict[str, float]:
    return {f"{r:g}": retracement(swing.high, swing.low, r, direction) for r in ratios}


def pullback_levels(swing: Swing) -> dict[str, float]:
    """Where a pullback inside the swing tends to find support/resistance.

    After an up-move a long looks for support at high - r x range; after a
    down-move a short looks for resistance at low + r x range.
    """
    rng = swing.size
    if swing.is_down_move:
        return {f"{r:g}": swing.low + r * rng for r in RETRACEMENTS}
    return {f"{r:g}": swing.high - r * rng for r in RETRACEMENTS}
