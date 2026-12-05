"""Request bodies for the HTTP API (responses are documented in the README)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class AccountIn(BaseModel):
    balance: float | None = Field(None, gt=0, description="Futures wallet balance in USDT")
    risk_pct: float | None = Field(None, gt=0, le=100, description="Risk per idea, % of balance (default 1)")
    leverage: int | None = Field(None, ge=1, le=125, description="Leave empty to get a suggestion")
    use_minimum: bool = Field(False, description="Size at the exchange minimum instead of a risk %")
    accept_high_risk: bool = Field(False, description="Explicit 'I accept' for risk above the cap")
    consecutive_losses: int = Field(0, ge=0, description="Losing ideas in a row (3+ triggers a cool-down)")


class LiquidationClusterIn(BaseModel):
    price: float
    side: Literal["long", "short"]
    notional_usd: float


class DerivativesIn(BaseModel):
    funding_rate: float | None = Field(None, description="Per funding period, e.g. -0.0001 = -0.01%")
    open_interest_change_pct: float | None = None
    price_change_pct: float | None = None
    long_short_ratio: float | None = None
    long_liquidations_usd: float | None = None
    short_liquidations_usd: float | None = None
    liquidation_clusters: list[LiquidationClusterIn] = []


class HeadlineIn(BaseModel):
    title: str
    source: str = "unknown"
    published_at: datetime
    coins: list[str] = []
    url: str | None = None


class MacroEventIn(BaseModel):
    name: str
    at: datetime
    impact: Literal["low", "medium", "high"] = "high"


class RegimeIn(BaseModel):
    fear_greed: int | None = Field(None, ge=0, le=100)
    btc_price: float | None = None
    btc_sma200: float | None = None
    btc_dominance_change_pct: float | None = None
    macro_events: list[MacroEventIn] = []


class FiltersIn(BaseModel):
    min_notional: float = 5.0
    min_qty: float = 0.0
    step_size: float = 0.0
    tick_size: float = 0.0
    maintenance_margin_rate: float = 0.005


class PlanRequest(BaseModel):
    """Analyze your own data, or let the API fetch whatever you leave out."""

    symbol: str = Field(..., examples=["SOLUSDT"])
    interval: str = Field("4h", examples=["4h"])
    source: Literal["binance", "bybit", "demo"] = "binance"
    direction: Literal["long", "short"] | None = None
    candles: list[list[float]] | None = Field(
        None, description="[[open_time_ms, open, high, low, close, volume], ...] oldest first, closed bars only"
    )
    htf_candles: list[list[float]] | None = Field(None, description="Higher-timeframe candles for the trend check")
    derivatives: DerivativesIn | None = None
    headlines: list[HeadlineIn] | None = None
    regime: RegimeIn | None = None
    filters: FiltersIn | None = None
    account: AccountIn = AccountIn()
    methods: list[str] | None = Field(None, description="Chart methods to use (default: all enabled)")

    @field_validator("candles", "htf_candles")
    @classmethod
    def _rows(cls, v):
        if v is not None and any(len(r) < 6 for r in v):
            raise ValueError("each candle needs 6 values: open_time_ms, open, high, low, close, volume")
        return v


class SizeRequest(BaseModel):
    balance: float = Field(..., gt=0, examples=[100])
    entry: float = Field(..., gt=0, examples=[56.0])
    stop: float = Field(..., gt=0, examples=[53.8])
    direction: Literal["long", "short"] = "long"
    risk_pct: float | None = Field(None, gt=0, le=100, examples=[2])
    leverage: int | None = Field(None, ge=1, le=125)
    use_minimum: bool = False
    accept_high_risk: bool = False
    symbol: str | None = Field(None, description="If set, exchange minimums are read live for this symbol")
    source: Literal["binance", "bybit", "demo"] = "binance"
    filters: FiltersIn | None = None


class FibRequest(BaseModel):
    high: float = Field(..., gt=0, examples=[74.2])
    low: float = Field(..., gt=0, examples=[51.8])
    direction: Literal["long", "short"] = "long"
