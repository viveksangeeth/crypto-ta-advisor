"""Bybit V5 public market data: the backup feed.

Docs: https://bybit-exchange.github.io/docs/v5/intro
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import httpx

from ..models import Candle, DerivativesSnapshot, SymbolFilters
from ..risk.exchange_filters import from_bybit_instrument
from .base import DataSourceError, get_json, make_client

BASE = "https://api.bybit.com"
INTERVALS = {"1m": "1", "3m": "3", "5m": "5", "15m": "15", "30m": "30", "1h": "60", "2h": "120",
             "4h": "240", "6h": "360", "12h": "720", "1d": "D", "1w": "W"}


def _check(payload: dict) -> dict:
    if payload.get("retCode") != 0:
        raise DataSourceError(f"bybit: {payload.get('retMsg')}")
    return payload


class Bybit:
    name = "bybit"

    def __init__(self, client: httpx.AsyncClient | None = None, base: str = BASE):
        self.client = client or make_client()
        self.base = base

    async def candles(self, symbol: str, interval: str, limit: int = 500) -> list[Candle]:
        data = _check(await get_json(self.client, f"{self.base}/v5/market/kline", {
            "category": "linear", "symbol": symbol.upper(), "interval": INTERVALS[interval], "limit": min(limit, 1000)}))
        rows = list(reversed(data["result"]["list"]))  # Bybit returns newest first
        candles = [
            Candle(datetime.fromtimestamp(int(r[0]) / 1000, tz=UTC), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5]))
            for r in rows
        ]
        return candles[:-1] if len(candles) > 1 else candles  # last bar is still forming

    async def derivatives(self, symbol: str) -> DerivativesSnapshot:
        sym = symbol.upper()
        tick, oi, ratio = await asyncio.gather(
            get_json(self.client, f"{self.base}/v5/market/tickers", {"category": "linear", "symbol": sym}),
            get_json(self.client, f"{self.base}/v5/market/open-interest", {"category": "linear", "symbol": sym, "intervalTime": "4h", "limit": 7}),
            get_json(self.client, f"{self.base}/v5/market/account-ratio", {"category": "linear", "symbol": sym, "period": "4h", "limit": 1}),
            return_exceptions=True,
        )
        snap = DerivativesSnapshot(as_of=datetime.now(UTC))
        if isinstance(tick, dict) and tick.get("retCode") == 0 and tick["result"]["list"]:
            t = tick["result"]["list"][0]
            snap.funding_rate = float(t.get("fundingRate") or 0)
            snap.price_change_pct = float(t.get("price24hPcnt") or 0) * 100
        if isinstance(oi, dict) and oi.get("retCode") == 0:
            rows = oi["result"]["list"]
            if len(rows) >= 2:
                newest, oldest = float(rows[0]["openInterest"]), float(rows[-1]["openInterest"])
                if oldest:
                    snap.open_interest_change_pct = (newest - oldest) / oldest * 100
        if isinstance(ratio, dict) and ratio.get("retCode") == 0 and ratio["result"]["list"]:
            r = ratio["result"]["list"][0]
            sell = float(r["sellRatio"])
            snap.long_short_ratio = float(r["buyRatio"]) / sell if sell else None
        return snap

    async def filters(self, symbol: str) -> SymbolFilters:
        data = _check(await get_json(self.client, f"{self.base}/v5/market/instruments-info", {"category": "linear", "symbol": symbol.upper()}))
        return from_bybit_instrument(data, symbol)
