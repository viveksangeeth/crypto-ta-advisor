"""The interface every market-data source implements.

Swapping Binance for Bybit (or anything else) means writing one class with
these three methods. Analysis and scoring never import a data source directly.
"""

from __future__ import annotations

from typing import Protocol

import httpx

from ..models import Candle, DerivativesSnapshot, SymbolFilters


class MarketData(Protocol):
    name: str

    async def candles(self, symbol: str, interval: str, limit: int = 500) -> list[Candle]: ...

    async def derivatives(self, symbol: str) -> DerivativesSnapshot: ...

    async def filters(self, symbol: str) -> SymbolFilters: ...


class DataSourceError(RuntimeError):
    """A source could not be reached or returned something unusable."""


def make_client(timeout: float = 10.0) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout, headers={"User-Agent": "crypto-ta-advisor/0.1"})


async def get_json(client: httpx.AsyncClient, url: str, params: dict | None = None):
    try:
        r = await client.get(url, params=params)
        r.raise_for_status()
        return r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise DataSourceError(f"{url}: {e}") from e
