"""HTTP API. Run with:  uvicorn ta_advisor.api.app:app --reload

Advice only: this service never holds trade-permission keys and never
places orders.
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import RedirectResponse

from .. import __version__
from ..config import DISCLAIMER, Settings
from ..data.base import DataSourceError, MarketData
from ..data.binance import Binance
from ..data.bybit import Bybit
from ..data.demo import DemoMarket, sol_derivatives, sol_headlines, sol_regime
from ..data.sentiment_feeds import fetch_cryptopanic, fetch_fear_greed, fetch_rss
from ..engines import fib as fib_engine
from ..engines import sentiment as sentiment_engine
from ..engines.indicators import sma
from ..engines.levels import last_swing, sr_channels
from ..engines.regime import fear_greed_label
from ..methods import all_methods
from ..models import (
    Candle,
    DerivativesSnapshot,
    Direction,
    Headline,
    LiquidationCluster,
    MacroEvent,
    RegimeInputs,
    SymbolFilters,
)
from ..news import NewsHub
from ..planner import AccountInputs, MarketContext, base_coin, build_card, gather_market
from ..risk.sizing import size_position
from .news import router as news_router
from .schemas import FibRequest, PlanRequest, SizeRequest

settings = Settings.from_env()


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.news = NewsHub()
    if os.getenv("TA_NEWS_LIVE", "1") != "0":
        await app.state.news.start()
    try:
        yield
    finally:
        await app.state.news.stop()

app = FastAPI(
    title="Crypto TA Advisor API",
    version=__version__,
    description=(
        "Explainable crypto trade ideas: technical analysis, derivatives positioning, news sentiment "
        "and market regime, scored 0-100 with risk-sized plans for small accounts.\n\n"
        f"**{DISCLAIMER}** This API never places orders."
    ),
    contact={"name": "vivek", "url": "https://github.com/viveksangeeth/crypto-ta-advisor"},
    license_info={"name": "MIT"},
    lifespan=lifespan,
)
app.include_router(news_router)


def _live_headlines(request: Request) -> list[Headline] | None:
    """Headlines from the live news hub, if it is running and has data."""
    hub: NewsHub | None = getattr(request.app.state, "news", None)
    if hub and hub.store.items:
        return hub.store.headlines(hours=24)
    return None


def _source(name: str) -> MarketData:
    return {"binance": Binance, "bybit": Bybit, "demo": DemoMarket}[name]()


def _parse_candles(rows: list[list[float]]) -> list[Candle]:
    return [Candle(datetime.fromtimestamp(r[0] / 1000, tz=UTC), *map(float, r[1:6])) for r in rows]


async def _candles(source: MarketData, symbol: str, interval: str, limit: int = 500) -> tuple[list[Candle], str, list[str]]:
    """Fetch candles, falling back from Binance to Bybit."""
    notes: list[str] = []
    try:
        return await source.candles(symbol, interval, limit), source.name, notes
    except (DataSourceError, KeyError) as e:
        if source.name != "binance":
            raise HTTPException(502, f"{source.name}: {e}") from e
        notes.append(f"binance unavailable ({e}); used bybit")
    try:
        return await Bybit().candles(symbol, interval, limit), "bybit", notes
    except (DataSourceError, KeyError) as e:
        raise HTTPException(502, f"No market data for {symbol}: {e}") from e


def _with_disclaimer(payload: dict) -> dict:
    payload.setdefault("disclaimer", DISCLAIMER)
    return payload


@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse("/docs")


@app.get("/health", tags=["meta"])
async def health():
    return {"status": "ok", "version": __version__, "places_orders": False, "disclaimer": DISCLAIMER}


@app.get("/v1/methods", tags=["analysis"], summary="List the chart methods the TA engine uses")
async def list_methods():
    return _with_disclaimer({
        "methods": [
            {"name": m.name, "weight": m.weight, "description": m.description, "enabled_by_default": m.enabled_by_default}
            for m in all_methods()
        ],
        "weights": settings.weights.as_dict(),
    })


@app.get("/v1/plan/{symbol}", tags=["signals"], summary="Signal card for a symbol, from live free data")
async def plan_symbol(
    request: Request,
    symbol: str,
    interval: str = "4h",
    htf: str | None = Query("1d", description="Higher timeframe for the trend check; empty to skip"),
    source: str = Query("binance", pattern="^(binance|bybit|demo)$"),
    direction: str | None = Query(None, pattern="^(long|short)$"),
    balance: float | None = Query(None, gt=0),
    risk_pct: float | None = Query(None, gt=0, le=100),
    leverage: int | None = Query(None, ge=1, le=125),
    use_minimum: bool = False,
    accept_high_risk: bool = False,
    news: bool = True,
    methods: str | None = Query(None, description="Comma-separated chart methods"),
):
    src = _source(source)
    candles, used, notes = await _candles(src, symbol, interval)
    htf_candles = None
    if htf and source != "demo":
        try:
            htf_candles = await (Bybit() if used == "bybit" else src).candles(symbol, htf, 250)
        except (DataSourceError, KeyError):
            notes.append(f"{htf} candles unavailable: trend check uses {interval}")

    if source == "demo":
        now = datetime.now(UTC)
        market = MarketContext(sol_derivatives(now), sol_headlines(now), sol_regime(), await src.filters(symbol), ["demo data: not live"])
    else:
        live = _live_headlines(request) if news else None
        market = await gather_market(Bybit() if used == "bybit" else src, symbol, settings, include_news=news and live is None)
        if live is not None:
            market.headlines = live
            notes.append(f"news: {len(live)} live headlines from the news hub")
    market.data_notes = notes + market.data_notes

    try:
        return build_card(
            symbol, interval, candles, market,
            AccountInputs(balance, risk_pct, leverage, use_minimum, accept_high_risk),
            settings, Direction(direction) if direction else None, htf_candles,
            methods.split(",") if methods else None, exchange=used,
        )
    except (ValueError, KeyError) as e:
        raise HTTPException(422, str(e)) from e


@app.post("/v1/plan", tags=["signals"], summary="Signal card from your own data (anything left out is fetched)")
async def plan_custom(req: PlanRequest, request: Request):
    src = _source(req.source)
    notes: list[str] = []
    if req.candles:
        candles, used = _parse_candles(req.candles), req.source
    else:
        candles, used, notes = await _candles(src, req.symbol, req.interval)

    need_fetch = req.derivatives is None or req.filters is None or req.regime is None or req.headlines is None
    fetched = MarketContext()
    if need_fetch:
        if req.source == "demo":
            now = datetime.now(UTC)
            fetched = MarketContext(sol_derivatives(now), sol_headlines(now), sol_regime(), await src.filters(req.symbol))
        else:
            live = _live_headlines(request) if req.headlines is None else None
            fetched = await gather_market(src, req.symbol, settings, include_news=req.headlines is None and live is None)
            if live is not None:
                fetched.headlines = live

    deriv = fetched.derivatives
    if req.derivatives:
        d = req.derivatives
        deriv = DerivativesSnapshot(
            d.funding_rate, d.open_interest_change_pct, d.price_change_pct, d.long_short_ratio,
            d.long_liquidations_usd, d.short_liquidations_usd,
            [LiquidationCluster(c.price, c.side, c.notional_usd) for c in d.liquidation_clusters],
        )
    headlines = fetched.headlines
    if req.headlines is not None:
        headlines = [Headline(h.title, h.source, h.published_at, tuple(h.coins), h.url) for h in req.headlines]
    regime = fetched.regime
    if req.regime:
        r = req.regime
        regime = RegimeInputs(r.fear_greed, r.btc_price, r.btc_sma200, r.btc_dominance_change_pct,
                              [MacroEvent(e.name, e.at, e.impact) for e in r.macro_events])
    filters = SymbolFilters(**req.filters.model_dump()) if req.filters else fetched.filters

    market = MarketContext(deriv, headlines, regime, filters, notes + fetched.data_notes)
    a = req.account
    try:
        return build_card(
            req.symbol, req.interval, candles, market,
            AccountInputs(a.balance, a.risk_pct, a.leverage, a.use_minimum, a.accept_high_risk, a.consecutive_losses),
            settings, Direction(req.direction) if req.direction else None,
            _parse_candles(req.htf_candles) if req.htf_candles else None, req.methods, exchange=used,
        )
    except (ValueError, KeyError) as e:
        raise HTTPException(422, str(e)) from e


@app.post("/v1/size", tags=["risk"], summary="Position size, leverage, margin and liquidation price")
async def size(req: SizeRequest):
    filters = SymbolFilters(**req.filters.model_dump()) if req.filters else SymbolFilters()
    note = None
    if req.symbol and not req.filters:
        try:
            filters = await _source(req.source).filters(req.symbol)
        except (DataSourceError, KeyError) as e:
            note = f"Live exchange filters unavailable ({e}); assumed a 5 USDT minimum."
    try:
        plan = size_position(
            req.balance, req.entry, req.stop, Direction(req.direction), req.risk_pct, filters,
            req.leverage, req.use_minimum, req.accept_high_risk, settings.risk,
        )
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    out = plan.to_dict()
    if note:
        out["warnings"].append(note)
    return _with_disclaimer(out)


@app.get("/v1/levels/{symbol}", tags=["analysis"], summary="Auto levels: S/R channels, swing, Fibonacci, SMA 50/200")
async def levels(symbol: str, interval: str = "4h", source: str = Query("binance", pattern="^(binance|bybit|demo)$")):
    candles, used, notes = await _candles(_source(source), symbol, interval)
    closes = [c.close for c in candles]
    swing = last_swing(candles, settings.levels.swing_lookback)
    return _with_disclaimer({
        "symbol": symbol.upper(),
        "exchange": used,
        "interval": interval,
        "price": closes[-1],
        "channels": [{"low": c.low, "high": c.high, "pivots": c.pivots, "strength": c.strength} for c in sr_channels(candles, settings.levels)],
        "swing": {"high": swing.high, "low": swing.low, "direction": "down" if swing.is_down_move else "up"} if swing else None,
        "fibonacci": {
            "bounce_long": fib_engine.levels(swing, Direction.LONG),
            "pullback": fib_engine.pullback_levels(swing),
        } if swing else None,
        "sma50": sma(closes, 50),
        "sma200": sma(closes, 200),
        "data_notes": notes,
    })


@app.post("/v1/fib", tags=["analysis"], summary="Fibonacci retracements for a swing")
async def fib(req: FibRequest):
    if req.high <= req.low:
        raise HTTPException(422, "high must be above low")
    d = Direction(req.direction)
    return _with_disclaimer({
        "high": req.high, "low": req.low, "direction": d.value,
        "levels": {f"{r:g}": round(fib_engine.retracement(req.high, req.low, r, d), 6) for r in fib_engine.RETRACEMENTS},
    })


@app.get("/v1/sentiment/{coin}", tags=["sentiment"], summary="Classified headlines and a sentiment score for one coin")
async def sentiment(request: Request, coin: str, direction: str = Query("long", pattern="^(long|short)$"), demo: bool = False):
    coin = base_coin(coin)
    live = None if demo else _live_headlines(request)
    if demo:
        headlines = sol_headlines()
    elif live is not None:
        headlines = live
    else:
        headlines = await fetch_rss()
        if settings.cryptopanic_token:
            try:
                headlines += await fetch_cryptopanic(settings.cryptopanic_token, coin)
            except DataSourceError:
                pass
    score, evidence = sentiment_engine.score(headlines, coin, Direction(direction), half_life_hours=settings.sentiment_half_life_hours)
    shocks = sentiment_engine.shocks(headlines, coin, window_hours=settings.shock_window_hours)
    return _with_disclaimer({
        "coin": coin,
        "direction": direction,
        "score": round(score, 1),
        "headlines": [e.reason for e in evidence],
        "shock_alerts": [{"title": h.title, "source": h.source, "url": h.url} for h in shocks],
    })


@app.get("/v1/market/fear-greed", tags=["sentiment"], summary="Crypto Fear & Greed index")
async def fear_greed():
    try:
        v = await fetch_fear_greed()
    except DataSourceError as e:
        raise HTTPException(502, str(e)) from e
    return _with_disclaimer({"value": v, "label": fear_greed_label(v), "source": "alternative.me"})
