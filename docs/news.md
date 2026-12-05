# Real-time news

Crypto reacts to headlines in minutes. The news hub runs in the background as
soon as the API starts, polls every source on its own schedule, and keeps a
de-duplicated, tagged feed that the signal scorer reads.

## Sources and trust

| Tier | Trust | Sources | Cost |
| --- | --- | --- | --- |
| official | 1.30 | Binance and Bybit announcements (listings, delistings, outages), Federal Reserve press releases, SEC press releases | Free |
| media | 0.75-1.00 | CoinDesk, The Block, Blockworks, Decrypt, Cointelegraph, CryptoSlate, Bitcoin Magazine | Free (RSS) |
| aggregator | 0.60-0.70 | Google News search, CryptoPanic | Free (CryptoPanic needs a free developer key) |
| social | 0.40-0.80 | Your curated Bluesky accounts; your curated X accounts | Bluesky free; X is paid per post read |
| community | 0.30 | r/CryptoCurrency | Free (RSS) |

Why trust matters:

- **Scoring:** each headline's weight in the sentiment score is its trust x
  recency (6 hour half-life) x corroboration.
- **Corroboration:** when several outlets report the same story it is merged
  into one item, led by the most trusted outlet, and its weight goes up (up to 1.5x).
- **Vetoes:** a hack, exploit, delisting or outage headline blocks new entries for
  that coin, but a low-trust item (below 0.5) only counts once a second source
  confirms it. One Reddit rumour can't block a plan.
- **Market-wide news** (Fed, SEC, CPI, tariffs) is tagged `MARKET` and counts
  for every coin at half weight.

## Breaking alerts

An alert fires when a story is high impact (hack, exploit, delisting, listing,
ETF decision, lawsuit, rate decision, outage...) and either comes from a source
with trust 0.85 or more, or is confirmed by a second outlet. Only stories from
the last hour alert, and the first poll of each source fills the backlog
silently, so restarting the API never floods you.

## Endpoints

```bash
curl "localhost:8000/v1/news?coin=SOL&min_trust=media&since_minutes=120"
curl "localhost:8000/v1/news/alerts"
curl "localhost:8000/v1/news/sources"          # trust, cost and live health of every source
curl -N "localhost:8000/v1/news/stream?coin=SOL"   # live Server-Sent Events
```

In a browser or dashboard:

```js
const es = new EventSource("/v1/news/stream?alerts_only=true");
es.addEventListener("alert", (e) => console.log(JSON.parse(e.data)));
```

Push your own items (a Telegram bot, a TradingView alert, a script):

```bash
curl -X POST localhost:8000/v1/news/ingest -H "X-Ingest-Token: $TA_INGEST_TOKEN" \
  -H 'content-type: application/json' -d '{"title": "Binance will delist XYZ", "source": "my-bot", "trust": 1.0}'
```

## Adding sources

- Extra RSS feeds: `TA_NEWS_EXTRA_RSS="Name|https://feed.url|0.8"`
- Bluesky accounts (free): `TA_BLUESKY_ACCOUNTS="handle.bsky.social:0.8,other.bsky.social"`
- X accounts (paid): `X_BEARER_TOKEN=...` and `TA_X_ACCOUNTS="handle:0.8,handle2"`. A curated list of
  20-40 accounts polled every 5 minutes costs roughly $40-75 a month at current pay-per-use pricing.
- A new kind of source: add a parser in `ta_advisor/news/parsers.py` and a `Source` in `sources.py`.

## Not included, on purpose

Unofficial X scrapers (break X's terms), Telegram channel scraping (fragile), and
paid social-metrics services like LunarCrush (a planned upgrade).
