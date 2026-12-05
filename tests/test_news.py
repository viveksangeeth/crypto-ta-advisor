import asyncio
import json
from datetime import timedelta
from email.utils import format_datetime
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from ta_advisor.engines import sentiment
from ta_advisor.models import Direction, utcnow
from ta_advisor.news import NewsHub, NewsStore, parsers, tagging
from ta_advisor.news.parsers import RawItem
from ta_advisor.news.sources import COMMUNITY, MEDIA, OFFICIAL, Source, default_sources

FIX = Path(__file__).parent / "fixtures"
MEDIA_SRC = Source("CoinDesk", "rss", "https://example.com/coindesk", MEDIA, 1.0)
REDDIT_SRC = Source("r/CryptoCurrency", "rss", "https://example.com/reddit", COMMUNITY, 0.3)
EXCHANGE_SRC = Source("Bybit Announcements", "bybit_announcements", "https://example.com/bybit", OFFICIAL, 1.3)


def rss_text():
    return (FIX / "rss.xml").read_text().replace("{NOW}", format_datetime(utcnow()))


def atom_text():
    return (FIX / "atom.xml").read_text().replace("{ISO}", utcnow().isoformat())


# ---- parsers ---------------------------------------------------------------
def test_rss_and_atom_parse():
    items = parsers.rss(rss_text())
    assert [i.title for i in items][0].startswith("Solana DEX exploited")
    assert items[0].url == "https://example.com/a"
    atom = parsers.rss(atom_text())
    assert atom[0].url == "https://reddit.com/r/x/1" and atom[0].author == "/u/someone"


def test_json_parsers():
    ms = int(utcnow().timestamp() * 1000)
    assert parsers.bybit_announcements({"result": {"list": [{"title": "New listing: XYZUSDT perpetual", "url": "u", "publishTime": ms}]}})[0].title.startswith("New listing")
    b = parsers.binance_announcements({"data": {"catalogs": [{"articles": [{"title": "Binance Will Delist ABC", "code": "c1", "releaseDate": ms}]}]}})
    assert b[0].url.endswith("/c1")
    bs = parsers.bluesky({"feed": [
        {"post": {"uri": "at://did/app.bsky.feed.post/3k", "author": {"handle": "news.bsky.social"}, "record": {"text": "SEC sues exchange", "createdAt": utcnow().isoformat()}}},
        {"reason": {"$type": "repost"}, "post": {"record": {"text": "repost"}}},
    ]})
    assert len(bs) == 1 and bs[0].url == "https://bsky.app/profile/news.bsky.social/post/3k"
    x = parsers.x_search({"data": [{"id": "9", "author_id": "1", "text": "BTC breaks out", "created_at": utcnow().isoformat()}], "includes": {"users": [{"id": "1", "username": "desk"}]}})
    assert x[0].url == "https://x.com/desk/status/9" and x[0].author == "desk"
    cp = parsers.cryptopanic({"results": [{"title": "t", "url": "u", "published_at": utcnow().isoformat(), "instruments": [{"code": "sol"}]}]})
    assert cp[0].coins == ("SOL",)


# ---- tagging ----------------------------------------------------------------
def test_tagging():
    assert {"SOL", "BTC"} <= set(tagging.tag_coins("Solana and Bitcoin rally"))
    assert "ETH" in tagging.tag_coins("$ETH ETF approved")
    assert "MARKET" in tagging.tag_coins("Fed holds rates as FOMC signals patience")
    assert "OP" not in tagging.tag_coins("OP-ED: what comes next")  # ambiguous symbols need $ or a name
    assert "security" in tagging.categories("Exchange hacked, funds drained")
    assert tagging.impact("Exchange hacked", 1.0) == "high"
    assert tagging.impact("Exchange hacked", 0.3) == "medium"  # low-trust source can't be high on its own


# ---- store --------------------------------------------------------------------
def test_store_merges_the_same_story_and_counts_sources():
    hub = NewsHub(sources=[])
    now = utcnow()
    hub.ingest(MEDIA_SRC, [RawItem("Solana DEX exploited for $30M as attacker drains pools", "a", now)], alert=False)
    hub.ingest(REDDIT_SRC, [RawItem("Solana DEX exploited for $30M, attacker drains pools", "b", now)], alert=False)
    assert len(hub.store.items) == 1
    item = hub.store.items[0]
    assert item.sources == ["CoinDesk", "r/CryptoCurrency"] and item.corroborated
    assert item.source == "CoinDesk"  # led by the most trusted outlet


def test_store_query_filters():
    hub = NewsHub(sources=[])
    now = utcnow()
    hub.ingest(MEDIA_SRC, [RawItem("Solana upgrade ships", "1", now), RawItem("Fed cuts rates by 25bp", "2", now)], alert=False)
    hub.ingest(REDDIT_SRC, [RawItem("XRP to the moon says random user", "3", now)], alert=False)
    titles = [i.title for i in hub.store.query(coin="SOL")]
    assert "Solana upgrade ships" in titles and "Fed cuts rates by 25bp" in titles  # market-wide news included
    assert all("XRP" not in t for t in titles)
    assert [i.title for i in hub.store.query(min_trust=0.75)] and all(i.trust >= 0.75 for i in hub.store.query(min_trust=0.75))


def test_old_items_ignored():
    hub = NewsHub(sources=[])
    hub.ingest(MEDIA_SRC, [RawItem("Ancient story", "x", utcnow() - timedelta(days=5))])
    assert not hub.store.items


# ---- alerts --------------------------------------------------------------------
def test_trusted_high_impact_story_alerts():
    hub = NewsHub(sources=[])
    evs = hub.ingest(EXCHANGE_SRC, [RawItem("Bybit will delist ABCUSDT perpetual", "u", utcnow())])
    assert [e.type for e in evs] == ["news", "alert"]


def test_first_poll_backlog_never_alerts():
    hub = NewsHub(sources=[])
    evs = hub.ingest(EXCHANGE_SRC, [RawItem("Bybit will delist ABCUSDT perpetual", "u", utcnow())], alert=False)
    assert [e.type for e in evs] == ["news"]


def test_rumour_alerts_only_once_confirmed():
    hub = NewsHub(sources=[])
    now = utcnow()
    first = hub.ingest(REDDIT_SRC, [RawItem("Solana DEX exploited for $30M as attacker drains pools", "r", now)])
    assert [e.type for e in first] == ["news"]
    second = hub.ingest(MEDIA_SRC, [RawItem("Solana DEX exploited for $30M as attacker drains pools", "c", now)])
    assert [e.type for e in second] == ["update", "alert"]
    assert len(hub.alerts) == 1


def test_low_trust_shock_does_not_veto_alone():
    now = utcnow()
    hub = NewsHub(sources=[])
    hub.ingest(REDDIT_SRC, [RawItem("Solana DEX exploited, funds drained", "r", now)], alert=False)
    assert sentiment.shocks(hub.store.headlines(), "SOL", now) == []
    hub.ingest(MEDIA_SRC, [RawItem("Solana DEX exploited, funds drained", "c", now)], alert=False)
    assert len(sentiment.shocks(hub.store.headlines(), "SOL", now)) == 1


def test_trust_and_corroboration_move_sentiment():
    now = utcnow()
    hub = NewsHub(sources=[])
    hub.ingest(MEDIA_SRC, [RawItem("Solana rally continues as adoption grows", "1", now)], alert=False)
    s, _ = sentiment.score(hub.store.headlines(), "SOL", Direction.LONG, now)
    assert s > 50


# ---- polling with a fake network -----------------------------------------------
def test_hub_polls_and_tracks_health():
    ms = int(utcnow().timestamp() * 1000)

    def handler(req: httpx.Request):
        if req.url.host == "rss.test":
            return httpx.Response(200, text=rss_text())
        if req.url.host == "bybit.test":
            return httpx.Response(200, json={"retCode": 0, "result": {"list": [{"title": "Bybit will list XYZUSDT", "url": "u", "publishTime": ms}]}})
        return httpx.Response(503)

    srcs = [Source("Feed", "rss", "https://rss.test/feed", MEDIA, 1.0),
            Source("Bybit", "bybit_announcements", "https://bybit.test/a", OFFICIAL, 1.3),
            Source("Broken", "rss", "https://down.test/feed", MEDIA, 1.0)]
    hub = NewsHub(sources=srcs, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    async def run():
        await hub.poll(srcs[0])
        await hub.poll(srcs[1])
        with pytest.raises(httpx.HTTPStatusError):
            await hub.poll(srcs[2])
        await hub.client.aclose()

    asyncio.run(run())
    assert len(hub.store.items) == 3
    assert hub.health["Feed"].ok and hub.health["Feed"].warmed_up


def test_default_sources_are_free_without_keys(monkeypatch):
    for k in ("X_BEARER_TOKEN", "CRYPTOPANIC_TOKEN", "TA_BLUESKY_ACCOUNTS", "TA_X_ACCOUNTS", "TA_NEWS_DISABLE"):
        monkeypatch.delenv(k, raising=False)
    srcs = default_sources()
    assert all(s.cost == "free" and s.needs_key is None for s in srcs)
    monkeypatch.setenv("TA_BLUESKY_ACCOUNTS", "news.example:0.8")
    monkeypatch.setenv("X_BEARER_TOKEN", "t")
    monkeypatch.setenv("TA_X_ACCOUNTS", "desk")
    monkeypatch.setenv("TA_NEWS_DISABLE", "r/CryptoCurrency")
    names = {s.name for s in default_sources()}
    assert "Bluesky @news.example" in names and "X curated list" in names and "r/CryptoCurrency" not in names


# ---- API -------------------------------------------------------------------------
@pytest.fixture
def api(monkeypatch):
    from ta_advisor.api.app import app

    with TestClient(app) as client:
        hub = app.state.news
        hub.store = NewsStore()
        hub.alerts.clear()
        hub._alerted.clear()
        now = utcnow()
        hub.ingest(EXCHANGE_SRC, [RawItem("Bybit will delist ABCUSDT perpetual", "u1", now)])
        hub.ingest(MEDIA_SRC, [RawItem("Solana validators ship upgrade", "u2", now)])
        yield client, hub


def test_news_endpoints(api, monkeypatch):
    client, hub = api
    body = client.get("/v1/news", params={"coin": "SOL"}).json()
    assert body["items"][0]["title"] == "Solana validators ship upgrade"
    assert client.get("/v1/news/alerts").json()["count"] == 1
    srcs = client.get("/v1/news/sources").json()
    assert srcs["sources"] and srcs["not_included"]
    # Plans use live headlines from the hub
    card = client.get("/v1/plan/SOLUSDT", params={"source": "demo"}).json()
    assert card["disclaimer"]


def test_ingest_requires_token(api, monkeypatch):
    client, hub = api
    monkeypatch.delenv("TA_INGEST_TOKEN", raising=False)
    assert client.post("/v1/news/ingest", json={"title": "Test item here"}).status_code == 403
    monkeypatch.setenv("TA_INGEST_TOKEN", "s3cret")
    assert client.post("/v1/news/ingest", json={"title": "Test item here"}, headers={"X-Ingest-Token": "nope"}).status_code == 401
    r = client.post("/v1/news/ingest", json={"title": "Binance will delist XYZ", "trust": 1.0, "coins": ["XYZ"]}, headers={"X-Ingest-Token": "s3cret"})
    assert r.status_code == 200 and [e["type"] for e in r.json()["events"]] == ["news", "alert"]


def test_stream_delivers_events():
    from ta_advisor.api.news import stream

    hub = NewsHub(sources=[])

    class Req:
        class app:  # noqa: N801
            class state:  # noqa: N801
                news = hub

        async def is_disconnected(self):
            return False

    async def run():
        resp = await stream(Req(), coin=None, alerts_only=False, min_trust="any")
        it = resp.body_iterator
        hello = await it.__anext__()
        hub.ingest(MEDIA_SRC, [RawItem("Solana upgrade ships", "z", utcnow())])
        ev = await asyncio.wait_for(it.__anext__(), 2)
        await it.aclose()
        return hello, ev

    hello, ev = asyncio.run(run())
    assert "hello" in hello
    assert ev.startswith("event: news") and json.loads(ev.split("data: ", 1)[1])["item"]["title"] == "Solana upgrade ships"
