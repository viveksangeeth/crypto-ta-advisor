"""All tunable numbers in one place.

The defaults follow the concept spec (sections 04 and 05). Override any of
them with environment variables prefixed TA_ (see .env.example) or by
passing a Settings object to the planner.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    return float(raw) if raw not in (None, "") else default


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    return int(raw) if raw not in (None, "") else default


@dataclass
class Weights:
    technicals: float = 0.45
    derivatives: float = 0.25
    sentiment: float = 0.20
    regime: float = 0.10

    def as_dict(self) -> dict[str, float]:
        return {
            "technicals": self.technicals,
            "derivatives": self.derivatives,
            "sentiment": self.sentiment,
            "regime": self.regime,
        }


@dataclass
class Thresholds:
    strong_score: float = 70
    strong_ta: float = 60
    watch_score: float = 55
    watch_ta: float = 50


@dataclass
class LevelSettings:
    pivot_period: int = 10          # SRchannel "pivot period"
    loopback: int = 300             # bars used to build channels
    channel_width_pct: float = 5.0  # % of the loopback range
    max_channels: int = 6
    swing_lookback: int = 200       # bars searched for the swing high/low
    wick_lookback: int = 6          # recent bars checked for defending wicks
    stop_buffer_pct: float = 0.0    # extra room below the wick low


@dataclass
class RiskSettings:
    default_risk_pct: float = 1.0
    max_risk_pct: float = 2.0       # above this needs accept_high_risk
    max_leverage: int = 5
    liq_safety_multiple: float = 2.0  # liq distance >= this x stop distance
    max_margin_fraction: float = 0.5  # never suggest using > 50% of balance
    taker_fee_pct: float = 0.05


@dataclass
class Settings:
    weights: Weights = field(default_factory=Weights)
    thresholds: Thresholds = field(default_factory=Thresholds)
    levels: LevelSettings = field(default_factory=LevelSettings)
    risk: RiskSettings = field(default_factory=RiskSettings)
    sentiment_half_life_hours: float = 6.0
    shock_window_hours: float = 12.0
    macro_veto_hours: float = 2.0
    stale_after_minutes: float = 2.0
    exchange: str = "binance"
    cryptopanic_token: str | None = None
    macro_calendar_path: str | None = None

    @classmethod
    def from_env(cls) -> Settings:
        s = cls()
        s.weights = Weights(
            technicals=_env_float("TA_WEIGHT_TECHNICALS", s.weights.technicals),
            derivatives=_env_float("TA_WEIGHT_DERIVATIVES", s.weights.derivatives),
            sentiment=_env_float("TA_WEIGHT_SENTIMENT", s.weights.sentiment),
            regime=_env_float("TA_WEIGHT_REGIME", s.weights.regime),
        )
        s.risk.max_risk_pct = _env_float("TA_MAX_RISK_PCT", s.risk.max_risk_pct)
        s.risk.max_leverage = _env_int("TA_MAX_LEVERAGE", s.risk.max_leverage)
        s.levels.pivot_period = _env_int("TA_PIVOT_PERIOD", s.levels.pivot_period)
        s.exchange = os.getenv("TA_EXCHANGE", s.exchange)
        s.cryptopanic_token = os.getenv("CRYPTOPANIC_TOKEN") or None
        s.macro_calendar_path = os.getenv("TA_MACRO_CALENDAR") or None
        return s


DISCLAIMER = (
    "Educational analysis only. Not financial, investment or trading advice. "
    "Scores are probabilities, not certainties, and past results do not "
    "guarantee future results. Leveraged trading can lose more than you plan. "
    "Every decision and its outcome is your own responsibility."
)
