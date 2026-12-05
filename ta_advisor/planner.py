"""The pipeline: analyze -> score -> size -> signal card (spec section 03).

`build_card` is pure: give it candles and context, get a card. `plan_live`
fetches everything from free sources first, then calls `build_card`.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime

from . import methods as _methods  # noqa: F401  (registers built-in chart methods)
from .config import DISCLAIMER, Settings
from .data.base import DataSourceError, MarketData
from .data.sentiment_feeds import fetch_cryptopanic, fetch_fear_greed, fetch_rss
from .engines import derivatives as deriv_engine
from .engines import fib
from .engines import regime as regime_engine
from .engines import sentiment as sentiment_engine
from .engines.regime import fear_greed_label
from .engines.ta import TAResult, analyze
from .models import (
    Candle,
    DerivativesSnapshot,
    Direction,
    Evidence,
    Headline,
    MacroEvent,
    RegimeInputs,
    SymbolFilters,
    utcnow,
)
from .risk.sizing import SizePlan, size_position
from .scoring import vetoes as veto_rules
from .scoring.scorer import combine


@dataclass
class AccountInputs:
    balance: float | None = None
    risk_pct: float | None = None
    leverage: int | None = None
    use_minimum: bool = False
    accept_high_risk: bool = False
    consecutive_losses: int = 0


@dataclass
class MarketContext:
    derivatives: DerivativesSnapshot | None = None
    headlines: list[Headline] = field(default_factory=list)
    regime: RegimeInputs | None = None
    filters: SymbolFilters = field(default_factory=SymbolFilters)
    data_notes: list[str] = field(default_factory=list)


def base_coin(symbol: str) -> str:
    s = symbol.upper().removesuffix(".P")
    for quote in ("USDT", "USDC", "BUSD", "USD"):
        if s.endswith(quote) and len(s) > len(quote):
            return s[: -len(quote)]
    return s


def _round(price: float, tick: float) -> float:
    if not tick or tick <= 0:
        return round(price, 6)
    decimals = max(0, -int(math.floor(math.log10(tick))))
    return round(round(price / tick) * tick, decimals)


def _reasons(evidence: Sequence[Evidence], only_scoring: bool = False) -> list[str]:
    items = [e for e in evidence if e.points != 0] if only_scoring else list(evidence)
    return [e.reason for e in items]


def build_card(
    symbol: str,
    interval: str,
    candles: Sequence[Candle],
    market: MarketContext,
    account: AccountInputs | None = None,
    settings: Settings | None = None,
    direction: Direction | None = None,
    htf_candles: Sequence[Candle] | None = None,
    method_names: Sequence[str] | None = None,
    exchange: str = "binance",
    now: datetime | None = None,
) -> dict:
    settings = settings or Settings()
    account = account or AccountInputs()
    now = now or utcnow()
    coin = base_coin(symbol)
    if len(candles) < 60:
        raise ValueError("need at least 60 closed candles for analysis")

    # 1. Technicals: try both directions unless one was asked for.
    dirs = [direction] if direction else [Direction.LONG, Direction.SHORT]
    results: list[TAResult] = [analyze(candles, d, settings.levels, htf_candles, method_names) for d in dirs]
    ta = max(results, key=lambda r: (r.plan is not None, r.score))
    d = ta.direction
    price = candles[-1].close
    tick = market.filters.tick_size

    # 2. Supporting components.
    deriv_score, deriv_ev = deriv_engine.score(market.derivatives, d, price)
    sent_score, sent_ev = sentiment_engine.score(market.headlines, coin, d, now, settings.sentiment_half_life_hours)
    reg_score, reg_ev = regime_engine.score(market.regime, d, coin, now)

    # 3. Sizing (only when there is a plan and a balance).
    sizing: SizePlan | None = None
    sizing_error = None
    if ta.plan and account.balance:
        try:
            sizing = size_position(
                account.balance, ta.plan.entry_mid, ta.plan.stop, d,
                risk_pct=account.risk_pct, filters=market.filters, leverage=account.leverage,
                use_minimum=account.use_minimum, accept_high_risk=account.accept_high_risk, cfg=settings.risk,
            )
        except ValueError as e:
            sizing_error = str(e)

    # 4. Vetoes.
    vetoes = []
    if v := veto_rules.macro_event(market.regime.macro_events if market.regime else [], now, settings.macro_veto_hours):
        vetoes.append(v)
    if v := veto_rules.coin_shock(sentiment_engine.shocks(market.headlines, coin, now, settings.shock_window_hours)):
        vetoes.append(v)
    vetoes += veto_rules.sizing(sizing, account.accept_high_risk)
    if v := veto_rules.stale_data(candles, interval, now, settings.stale_after_minutes):
        vetoes.append(v)
    if v := veto_rules.cooldown(account.consecutive_losses):
        vetoes.append(v)
    if ta.plan is None:
        vetoes.append(veto_rules.Veto("no_level", "No S/R level with room to a target for either direction"))

    result = combine(
        {"technicals": ta.score, "derivatives": deriv_score, "sentiment": sent_score, "regime": reg_score},
        settings.weights, settings.thresholds, vetoes,
    )

    plan_out = None
    if ta.plan:
        p = ta.plan
        rr = p.reward_risk()
        plan_out = {
            "bias": f"{'Swing long' if d is Direction.LONG else 'Swing short'}",
            "entry_zone": [_round(p.entry_low, tick), _round(p.entry_high, tick)],
            "entry_mid": _round(p.entry_mid, tick),
            "stop": _round(p.stop, tick),
            "targets": [{"label": n, "price": _round(t, tick), "reward_risk": round(r, 2)} for (n, t), r in zip(p.targets, rr, strict=True)],
            "invalidation": _round(p.invalidation, tick),
            "alt_trigger": (
                {"type": "breakout" if d is Direction.LONG else "breakdown", "price": _round(p.alt_trigger, tick),
                 "rule": f"{'Close and hold above' if d is Direction.LONG else 'Close and hold below'} {_round(p.alt_trigger, tick)}"}
                if p.alt_trigger else None
            ),
        }

    action = {
        "strong_setup": "Full plan: review on your chart and decide.",
        "watch": "Watch: set an alert at the entry zone and wait for the trigger.",
        "no_signal": "No signal: conditions are not lined up.",
        "vetoed": "No signal: a hard stop is active (see vetoes).",
    }[result.tier]

    fg = market.regime.fear_greed if market.regime else None
    return {
        "symbol": symbol.upper(),
        "coin": coin,
        "exchange": exchange,
        "interval": interval,
        "generated_at": now.isoformat(),
        "price": _round(price, tick),
        "direction": d.value,
        "tier": result.tier,
        "action": action,
        "setup_score": result.score,
        "confidence": result.confidence,
        "components": result.components,
        "weights": result.weights,
        "plan": plan_out,
        "sizing": sizing.to_dict() if sizing else ({"error": sizing_error} if sizing_error else None),
        "vetoes": [{"code": v.code, "reason": v.reason} for v in result.vetoes],
        "why": {
            "technicals": [{"method": e.method, "points": e.points, "max": e.max_points, "reason": e.reason} for e in ta.evidence],
            "derivatives": _reasons(deriv_ev),
            "sentiment": _reasons(sent_ev),
            "regime": _reasons(reg_ev),
        },
        "levels": {
            "channels": [{"low": _round(c.low, tick), "high": _round(c.high, tick), "pivots": c.pivots, "strength": c.strength} for c in ta.channels],
            "swing": {"high": ta.swing.high, "low": ta.swing.low, "direction": "down" if ta.swing.is_down_move else "up"} if ta.swing else None,
            "fibonacci": {k: _round(v, tick) for k, v in fib.levels(ta.swing, d).items()} if ta.swing else {},
            "sma50": _round(ta.sma50, tick) if ta.sma50 else None,
            "sma200": _round(ta.sma200, tick) if ta.sma200 else None,
        },
        "market": {
            "funding_rate": market.derivatives.funding_rate if market.derivatives else None,
            "open_interest_change_pct": market.derivatives.open_interest_change_pct if market.derivatives else None,
            "fear_greed": {"value": fg, "label": fear_greed_label(fg)} if fg is not None else None,
        },
        "data_notes": market.data_notes,
        "disclaimer": DISCLAIMER,
    }


def load_calendar(path: str | None) -> list[MacroEvent]:
    """Read high-impact events (CPI, FOMC...) from a small JSON file you maintain.

    Format: [{"name": "US CPI", "at": "2026-12-10T13:30:00Z", "impact": "high"}]
    """
    if not path or not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as fh:
        rows = json.load(fh)
    return [MacroEvent(r["name"], datetime.fromisoformat(r["at"].replace("Z", "+00:00")), r.get("impact", "high")) for r in rows]


async def gather_market(
    source: MarketData,
    symbol: str,
    settings: Settings,
    include_news: bool = True,
) -> MarketContext:
    """Fetch derivatives, filters, headlines and regime. Failures degrade to neutral."""
    coin = base_coin(symbol)
    ctx = MarketContext()

    async def safe(coro, label: str):
        try:
            return await coro
        except (DataSourceError, KeyError) as e:
            ctx.data_notes.append(f"{label} unavailable: {e}")
            return None

    tasks = [
        safe(source.derivatives(symbol), "derivatives"),
        safe(source.filters(symbol), "exchange filters"),
        safe(fetch_fear_greed(), "fear & greed"),
        safe(source.candles("BTCUSDT", "1d", 210), "BTC daily candles"),
    ]
    if include_news:
        tasks.append(safe(fetch_rss(), "rss news"))
        if settings.cryptopanic_token:
            tasks.append(safe(fetch_cryptopanic(settings.cryptopanic_token, coin), "cryptopanic"))
    out = await asyncio.gather(*tasks)
    ctx.derivatives = out[0]
    if out[1]:
        ctx.filters = out[1]
    btc = out[3] or []
    btc_closes = [c.close for c in btc]
    ctx.regime = RegimeInputs(
        fear_greed=out[2],
        btc_price=btc_closes[-1] if btc_closes else None,
        btc_sma200=sum(btc_closes[-200:]) / 200 if len(btc_closes) >= 200 else None,
        macro_events=load_calendar(settings.macro_calendar_path),
    )
    for batch in out[4:]:
        if batch:
            ctx.headlines.extend(batch)
    return ctx
