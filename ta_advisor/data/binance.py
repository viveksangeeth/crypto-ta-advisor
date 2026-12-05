"""Binance USD(S)-M Futures public REST. No API key needed for market data.

Docs: https://developers.binance.com/docs/derivatives/usds-margined-futures
Note: Binance blocks some regions (e.g. the US) and some cloud providers.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import httpx

from ..models import Candle, DerivativesSnapshot, SymbolFilters
from ..risk.exchange_filters import from_binance_exchange_info
from .base import get_json, make_client

BASE = "https://fapi.binance.com"


def parse_klines(rows: list) -> list[Candle]:
    return [
        Candle(
            open_time=datetime.fromtimestamp(r[0] / 1000, tz=UTC),
            open=float(r[1]), high=float(r[2]), low=float(r[3]), close=float(r[4]), volume=float(r[5]),
        )
        for r in rows
    ]


class Binance:
    name = "binance"

    def __init__(self, client: httpx.AsyncClient | None = None, base: str = BASE):
        self.client = client or make_client()
        self.base = base
        self._exchange_info: dict | None = None

    async def candles(self, symbol: str, interval: str, limit: int = 500) -> list[Candle]:
        rows = await get_json(self.client, f"{self.base}/fapi/v1/klines", {"symbol": symbol.upper(), "interval": interval, "limit": limit})
        candles = parse_klines(rows)
        # Drop the still-forming candle so analysis only uses closed bars.
        now = datetime.now(UTC)
        if len(rows) > 1 and rows[-1][6] / 1000 > now.timestamp():
            candles = candles[:-1]
        return candles

    async def derivatives(self, symbol: str) -> DerivativesSnapshot:
        sym = symbol.upper()
        premium, oi_hist, ratio = await asyncio.gather(
            get_json(self.client, f"{self.base}/fapi/v1/premiumIndex", {"symbol": sym}),
            get_json(self.client, f"{self.base}/futures/data/openInterestHist", {"symbol": sym, "period": "4h", "limit": 7}),
            get_json(self.client, f"{self.base}/futures/data/globalLongShortAccountRatio", {"symbol": sym, "period": "4h", "limit": 1}),
            return_exceptions=True,
        )
        snap = DerivativesSnapshot(as_of=datetime.now(UTC))
        if isinstance(premium, dict):
            snap.funding_rate = float(premium.get("lastFundingRate", 0))
        if isinstance(oi_hist, list) and len(oi_hist) >= 2:
            first, last = float(oi_hist[0]["sumOpenInterest"]), float(oi_hist[-1]["sumOpenInterest"])
            if first:
                snap.open_interest_change_pct = (last - first) / first * 100
            p0 = float(oi_hist[0]["sumOpenInterestValue"]) / first if first else 0
            p1 = float(oi_hist[-1]["sumOpenInterestValue"]) / last if last else 0
            if p0:
                snap.price_change_pct = (p1 - p0) / p0 * 100
        if isinstance(ratio, list) and ratio:
            snap.long_short_ratio = float(ratio[-1]["longShortRatio"])
        # Liquidations come from the forceOrder WebSocket stream (Phase 1 collector);
        # pass them in via the POST /v1/plan body until that runs.
        return snap

    async def filters(self, symbol: str) -> SymbolFilters:
        if self._exchange_info is None:
            self._exchange_info = await get_json(self.client, f"{self.base}/fapi/v1/exchangeInfo")
        return from_binance_exchange_info(self._exchange_info, symbol)
