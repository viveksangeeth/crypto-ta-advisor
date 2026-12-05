"""Parse exchange trading rules into SymbolFilters. Never hard-code minimums."""

from __future__ import annotations

from ..models import SymbolFilters


def from_binance_exchange_info(info: dict, symbol: str) -> SymbolFilters:
    """Parse /fapi/v1/exchangeInfo for one symbol (filters MIN_NOTIONAL, LOT_SIZE, PRICE_FILTER)."""
    for s in info.get("symbols", []):
        if s.get("symbol") != symbol.upper():
            continue
        by_type = {flt["filterType"]: flt for flt in s.get("filters", [])}
        lot = by_type.get("LOT_SIZE", {})
        price = by_type.get("PRICE_FILTER", {})
        mn = by_type.get("MIN_NOTIONAL", {})
        return SymbolFilters(
            min_notional=float(mn.get("notional", mn.get("minNotional", 5))),
            min_qty=float(lot.get("minQty", 0)),
            step_size=float(lot.get("stepSize", 0)),
            tick_size=float(price.get("tickSize", 0)),
            maintenance_margin_rate=float(s.get("maintMarginPercent", 0.5)) / 100 or 0.005,
        )
    raise KeyError(f"{symbol} not found in Binance exchangeInfo")


def from_bybit_instrument(info: dict, symbol: str) -> SymbolFilters:
    """Parse /v5/market/instruments-info?category=linear."""
    for s in info.get("result", {}).get("list", []):
        if s.get("symbol") != symbol.upper():
            continue
        lot = s.get("lotSizeFilter", {})
        price = s.get("priceFilter", {})
        return SymbolFilters(
            min_notional=float(lot.get("minNotionalValue", 5)),
            min_qty=float(lot.get("minOrderQty", 0)),
            step_size=float(lot.get("qtyStep", 0)),
            tick_size=float(price.get("tickSize", 0)),
        )
    raise KeyError(f"{symbol} not found in Bybit instruments-info")
