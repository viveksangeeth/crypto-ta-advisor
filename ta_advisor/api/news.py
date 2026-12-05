"""Real-time news endpoints."""

from __future__ import annotations

import asyncio
import hmac
import json
import os
from datetime import datetime, timedelta

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ..config import DISCLAIMER
from ..models import utcnow
from ..news import NewsHub
from ..news.sources import NOT_INCLUDED

router = APIRouter(prefix="/v1/news", tags=["news"])

TRUST_LEVELS = {"any": 0.0, "community": 0.3, "social": 0.5, "media": 0.75, "official": 1.2}


def hub_of(request: Request) -> NewsHub:
    if not hasattr(request.app.state, "news"):  # app used without its lifespan (e.g. some test clients)
        request.app.state.news = NewsHub()
    return request.app.state.news


@router.get("", summary="Latest news, de-duplicated, tagged by coin, impact and sentiment")
async def latest(
    request: Request,
    coin: str | None = Query(None, description="e.g. SOL. Market-wide news (Fed, SEC) is included unless market=false"),
    market: bool = True,
    min_trust: str = Query("any", pattern="^(any|community|social|media|official)$"),
    impact: str | None = Query(None, pattern="^(low|medium|high)$", description="Minimum impact"),
    since_minutes: int | None = Query(None, ge=1, le=2880),
    limit: int = Query(50, ge=1, le=500),
):
    hub = hub_of(request)
    since = utcnow() - timedelta(minutes=since_minutes) if since_minutes else None
    items = hub.store.query(coin, since, TRUST_LEVELS[min_trust], impact, None, market, limit)
    return {"count": len(items), "live": hub.running, "items": [i.to_dict() for i in items], "disclaimer": DISCLAIMER}


@router.get("/alerts", summary="Breaking alerts: high-impact stories from trusted or confirmed sources")
async def alerts(request: Request, coin: str | None = None, limit: int = Query(50, ge=1, le=200)):
    evs = [e for e in reversed(hub_of(request).alerts) if not coin or coin.upper() in e.item.coins or "MARKET" in e.item.coins]
    return {"count": len(evs[:limit]), "alerts": [e.to_dict() for e in evs[:limit]], "disclaimer": DISCLAIMER}


@router.get("/sources", summary="Every source, its trust tier, cost and live health")
async def sources(request: Request):
    hub = hub_of(request)
    rows = []
    for s in sorted(hub.sources, key=lambda s: -s.trust):
        h = hub.health.get(s.name)
        rows.append({
            "name": s.name, "tier": s.tier, "trust": s.trust, "poll_seconds": s.poll_seconds, "cost": s.cost,
            "needs_key": s.needs_key, "ok": h.ok if h else None,
            "last_success": h.last_success.isoformat() if h and h.last_success else None,
            "last_error": h.last_error if h else None, "items_seen": h.items_seen if h else 0,
        })
    return {"live": hub.running, "sources": rows, "not_included": NOT_INCLUDED}


@router.get("/stream", summary="Live stream (Server-Sent Events) of new stories and alerts")
async def stream(
    request: Request,
    coin: str | None = None,
    alerts_only: bool = False,
    min_trust: str = Query("any", pattern="^(any|community|social|media|official)$"),
):
    hub = hub_of(request)
    floor = TRUST_LEVELS[min_trust]

    def wanted(ev) -> bool:
        it = ev.item
        if alerts_only and ev.type != "alert":
            return False
        if coin and coin.upper() not in it.coins and "MARKET" not in it.coins:
            return False
        return it.effective_trust >= floor

    async def gen():
        q = hub.subscribe()
        try:
            yield f"event: hello\ndata: {json.dumps({'live': hub.running, 'disclaimer': DISCLAIMER})}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15)
                except TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                if wanted(ev):
                    yield f"event: {ev.type}\ndata: {json.dumps(ev.to_dict())}\n\n"
        finally:
            hub.unsubscribe(q)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class IngestItem(BaseModel):
    title: str = Field(..., min_length=3, max_length=500)
    source: str = "webhook"
    url: str | None = None
    trust: float = Field(0.6, ge=0, le=1.3)
    published_at: datetime | None = None
    coins: list[str] = []


@router.post("/ingest", summary="Push your own item (script, bot, TradingView alert). Needs TA_INGEST_TOKEN")
async def ingest(request: Request, item: IngestItem, x_ingest_token: str | None = Header(None)):
    expected = os.getenv("TA_INGEST_TOKEN")
    if not expected:
        raise HTTPException(403, "Ingest is off. Set TA_INGEST_TOKEN to turn it on.")
    if not x_ingest_token or not hmac.compare_digest(x_ingest_token, expected):
        raise HTTPException(401, "Wrong or missing X-Ingest-Token header")
    events = hub_of(request).push(item.title, item.source, item.url, item.trust, item.published_at, tuple(c.upper() for c in item.coins))
    return {"events": [e.to_dict() for e in events]}
