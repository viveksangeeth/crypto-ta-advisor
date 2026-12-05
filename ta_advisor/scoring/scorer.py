"""Combine component scores into a setup score (spec 4.2).

    score = 0.45 TA + 0.25 Deriv + 0.20 Sent + 0.10 Regime

    any veto            -> no signal (show reason)
    score>=70, TA>=60   -> "strong_setup"  (full plan)
    score>=55, TA>=50   -> "watch"         (alert at trigger price)
    else                -> no signal

Confidence measures how much the components agree. It is low when, say,
the chart says long but the news is bearish.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass

from ..config import Thresholds, Weights
from .vetoes import Veto


@dataclass
class ScoreResult:
    score: float
    tier: str
    confidence: str
    components: dict[str, float]
    weights: dict[str, float]
    vetoes: list[Veto]


def combine(components: dict[str, float], weights: Weights, thresholds: Thresholds, vetoes: list[Veto]) -> ScoreResult:
    w = weights.as_dict()
    total_w = sum(w.values()) or 1.0
    score = sum(components[k] * w[k] for k in w) / total_w
    ta = components["technicals"]

    if vetoes:
        tier = "vetoed"
    elif score >= thresholds.strong_score and ta >= thresholds.strong_ta:
        tier = "strong_setup"
    elif score >= thresholds.watch_score and ta >= thresholds.watch_ta:
        tier = "watch"
    else:
        tier = "no_signal"

    # Agreement: how many supporting components point the same way as TA,
    # and how spread out they are.
    others = [components[k] for k in ("derivatives", "sentiment", "regime")]
    against = sum(1 for v in others if v < 45)
    spread = statistics.pstdev([ta, *others])
    if against == 0 and spread < 18:
        confidence = "high"
    elif against <= 1 and spread < 28:
        confidence = "medium"
    else:
        confidence = "low"

    return ScoreResult(round(score, 1), tier, confidence, {k: round(v, 1) for k, v in components.items()}, w, vetoes)
