<p align="center">
  <img src="assets/hero.jpg" alt="Crypto TA Advisor: a marked-up SOL chart with S/R channel, Fibonacci targets, stop and a risk slip" width="100%">
</p>

<p align="center">
  <a href="https://github.com/viveksangeeth/crypto-ta-advisor/actions/workflows/ci.yml"><img src="https://github.com/viveksangeeth/crypto-ta-advisor/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-1B1A17" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/FastAPI-API-1B1A17" alt="FastAPI">
  <img src="https://img.shields.io/badge/data-free%20public%20APIs-C8402A" alt="Free data">
  <img src="https://img.shields.io/badge/license-MIT-1B1A17" alt="MIT">
</p>

# Crypto TA Advisor

**An API that turns a chart, derivatives positioning and the news into one clear, risk-sized trade idea.**

Charts tell you *where* price might react. Funding, liquidations and headlines tell you *whether* it is likely to.
Crypto TA Advisor reads both, scores the setup from 0 to 100 with a plain-English reason for every point, and
hands you a plan: entry zone, stop, targets, invalidation, position size that fits the exchange minimum, and the
liquidation price.

It is **advice only**. It holds no exchange keys and never places an order. You decide, and you click.

> [!IMPORTANT]
> **Not financial advice.** This project produces educational analysis only. Scores are probabilities, not
> certainties. Leveraged trading can lose more than you plan. Read [DISCLAIMER.md](DISCLAIMER.md).

---

## What you get back

```bash
curl "localhost:8000/v1/plan/SOLUSDT?balance=100&risk_pct=2&leverage=3"
```

```jsonc
{
  "symbol": "SOLUSDT", "interval": "4h", "direction": "long",
  "tier": "strong_setup",              // strong_setup | watch | no_signal | vetoed
  "setup_score": 71.3, "confidence": "high",
  "components": { "technicals": 69.5, "derivatives": 90, "sentiment": 57.7, "regime": 60 },
  "plan": {
    "bias": "Swing long",
    "entry_zone": [55.8, 56.3], "stop": 53.8, "invalidation": 51.8,
    "targets": [
      { "label": "Fib 0.382", "price": 60.357, "reward_risk": 1.91 },
      { "label": "Fib 0.5",   "price": 63.0,   "reward_risk": 3.09 },
      { "label": "Fib 0.618", "price": 65.643, "reward_risk": 4.26 }
    ],
    "alt_trigger": { "type": "breakout", "price": 58.5, "rule": "Close and hold above 58.5" }
  },
  "sizing": {
    "status": "ok", "notional": 49.32, "leverage": 3, "margin": 16.44,
    "liquidation_price": 37.65, "loss_at_stop": 1.98, "actual_risk_pct": 1.98,
    "checks": { "meets_exchange_minimum": true, "liquidation_beyond_stop": true,
                "margin_within_balance": true, "risk_within_cap": true }
  },
  "vetoes": [],
  "why": {
    "technicals": [
      { "method": "sr_retest", "points": 22.5, "max": 25, "reason": "Retesting S/R channel 55.8-56.3 (3 pivots)" },
      { "method": "wick_rejection", "points": 15, "max": 15, "reason": "4 long lower wicks defended the zone in the last 6 bars" }
    ],
    "derivatives": ["Funding -0.010%: shorts paying", "$40M of short liquidations clustered at 60: squeeze fuel"],
    "regime": ["Fear & Greed 12 (Extreme Fear): supports capitulation longs"]
  },
  "disclaimer": "Educational analysis only. Not financial, investment or trading advice. ..."
}
```

*(Shortened. Values from the built-in demo data, which recreates a real SOL plan.)*

<p align="center"><img src="assets/scoring.jpg" alt="How a setup is scored: four weighted components and the reasons behind every point" width="100%"></p>

## How it thinks

```
  1 INGEST          2 ANALYZE                      3 DECIDE                    4 OUTPUT
  Binance / Bybit   TA engine  (chart methods)     Score  0.45 TA              Signal card (JSON)
  candles, funding, Derivatives engine             +0.25 Deriv +0.20 Sent      No orders. Ever.
  OI, L/S ratio     Sentiment engine               +0.10 Regime
  RSS headlines     Regime engine                  Vetoes override everything
  Fear & Greed                                     Risk & sizing module
```

| Component | Weight | What earns points (for a long, mirrored for shorts) |
| --- | --- | --- |
| **Technicals** | 45% | Retest of a tested S/R channel, Fibonacci confluence, long lower wicks or a swept low reclaimed, volume spike on the reaction, trend vs SMA 50/200, RSI divergence, room to target of at least 2x the stop |
| **Derivatives** | 25% | Negative funding while price holds support, OI rising with price, short-liquidation clusters above price, a long-liquidation cascade just flushed. Extreme positive funding takes points away |
| **Sentiment** | 20% | Classified headlines from the last 24h, weighted by source and decayed with a 6h half-life |
| **Regime** | 10% | Fear & Greed (extreme fear supports capitulation longs), BTC vs its SMA 200, BTC dominance, upcoming macro events |

**Tiers:** `strong_setup` needs score >= 70 and TA >= 60. `watch` needs score >= 55 and TA >= 50. Anything less is `no_signal`.
Technicals decide *where* to act; the rest decide *how confident* to be.

**Vetoes** (any one means no signal, with the reason shown): a high-impact macro event within 2 hours, a coin-specific
hack, exploit, delisting or outage headline in the last 12 hours, a stop so wide the smallest legal size breaks the risk cap,
liquidation that would trigger before the stop, stale data, or 3 losing ideas in a row (cool-down).

## Real-time news

Crypto reacts to headlines in minutes, so a news hub runs in the background as soon as the API starts.
It polls exchanges' own announcements, the Fed and the SEC, seven established crypto newsrooms, Google News and
Reddit, each on its own schedule. Every story is de-duplicated across outlets, tagged with its coins, category and
impact, and classified bullish or bearish.

| Tier | Trust | Sources |
| --- | --- | --- |
| official | 1.30 | Binance and Bybit announcements, Federal Reserve, SEC |
| media | 0.75-1.00 | CoinDesk, The Block, Blockworks, Decrypt, Cointelegraph, CryptoSlate, Bitcoin Magazine |
| aggregator | 0.60-0.70 | Google News, CryptoPanic (free key) |
| social | 0.40-0.80 | Your curated Bluesky accounts (free) or X accounts (paid, optional) |
| community | 0.30 | r/CryptoCurrency |

- **Trusted and confirmed news counts more.** When several outlets report the same story it is merged and its weight rises.
- **One rumour can't block a plan.** A hack or delisting headline from a low-trust source only vetoes once a second source confirms it.
- **Breaking alerts** fire for high-impact stories from trusted or confirmed sources, live over Server-Sent Events.

```bash
curl -N "localhost:8000/v1/news/stream?coin=SOL&alerts_only=true"
```

Everything is free by default. Details, costs and how to add sources: [docs/news.md](docs/news.md).

## Risk first, for small accounts

With a small futures account the exchange minimum often decides your risk, not your plan. The sizing module makes
that visible before you enter.

```
stop_dist %  = |entry - stop| / entry
notional     = (account x risk %) / stop_dist %
margin       = notional / leverage
liq (long)   = entry x (1 - 1/leverage + maintenance_margin_rate)
```

- Minimum order size and step size are read live from the exchange, never hard-coded.
- Leverage is *derived from the stop*: the lowest leverage that keeps margin under half the balance, capped so the
  liquidation price stays at least 2x the stop distance away. Higher leverage only shrinks margin; it never increases the loss.
- Risk above 2% per idea returns `needs_confirmation` until you send `accept_high_risk=true`.
- Isolated margin only.

```bash
curl -X POST localhost:8000/v1/size -H 'content-type: application/json' \
  -d '{"balance": 6.76, "entry": 56.0, "stop": 53.8, "use_minimum": true, "leverage": 5, "symbol": "SOLUSDT"}'
# -> notional ~$5.04, loss at stop ~$0.20 (2.9%), liquidation ~45.1, status "needs_confirmation"
```

## Quick start

```bash
git clone https://github.com/viveksangeeth/crypto-ta-advisor
cd crypto-ta-advisor
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
uvicorn ta_advisor.api.app:app --reload
```

Open **http://localhost:8000/docs** for the interactive API.

No network or exchange access yet? Add `source=demo` to any market endpoint to use built-in data:

```bash
curl "localhost:8000/v1/plan/SOLUSDT?source=demo&balance=100&risk_pct=2"
```

With Docker:

```bash
cp .env.example .env && cp calendar.example.json calendar.json
docker compose up --build
```

> Binance blocks some regions (for example the US) and some cloud hosts. The API falls back to Bybit automatically,
> or set `source=bybit`. Run it on your own computer or a small VPS that can reach the exchange.

## Endpoints

| Method | Path | What it does |
| --- | --- | --- |
| `GET` | `/v1/plan/{symbol}` | Full signal card from live free data. Query: `interval`, `htf`, `source`, `direction`, `balance`, `risk_pct`, `leverage`, `use_minimum`, `accept_high_risk`, `news`, `methods` |
| `POST` | `/v1/plan` | Same card from your own candles, derivatives, headlines or regime data. Anything you leave out is fetched |
| `POST` | `/v1/size` | Position size, leverage, margin, liquidation price and exchange-minimum checks |
| `GET` | `/v1/levels/{symbol}` | Auto levels: S/R channels, last swing, Fibonacci, SMA 50/200 |
| `POST` | `/v1/fib` | Fibonacci retracements for any swing |
| `GET` | `/v1/sentiment/{coin}` | Classified headlines, a sentiment score and shock alerts |
| `GET` | `/v1/market/fear-greed` | Crypto Fear & Greed index |
| `GET` | `/v1/news` | Live news, filtered by `coin`, `min_trust`, `impact`, `since_minutes` |
| `GET` | `/v1/news/stream` | Real-time stream (Server-Sent Events) of new stories and breaking alerts |
| `GET` | `/v1/news/alerts` | Recent breaking alerts |
| `GET` | `/v1/news/sources` | Every source with its trust tier, cost and live health |
| `POST` | `/v1/news/ingest` | Push your own items from a bot or alert (needs `TA_INGEST_TOKEN`) |
| `GET` | `/v1/methods` | The chart methods the TA engine uses, with weights |
| `GET` | `/health` | Status. Always reports `places_orders: false` |

## Teach it your own chart method

The technicals score is built from small, independent **chart methods**. Each one looks for one thing and says what
it saw. Adding yours is one decorated function:

```python
from ta_advisor.methods import ChartContext, chart_method

@chart_method("ema21_bounce", weight=10, description="Price bounced off the 21 EMA")
def ema21_bounce(ctx: ChartContext):
    ...
    return ctx.evidence(10, "Bounced off the 21 EMA")
```

It joins the score automatically, shows up in `/v1/methods` and in every card's `why`. You can turn methods on and off
per request with `?methods=sr_retest,wick_rejection`. Full guide: [docs/adding-a-method.md](docs/adding-a-method.md).

## Data sources (all free for the MVP)

| Source | Used for |
| --- | --- |
| Binance USD(S)-M Futures public API | Candles, funding, open interest, long/short ratio, exchange minimums |
| Bybit V5 public API | Backup feed for all of the above |
| Binance and Bybit announcements, Federal Reserve, SEC | Official news: listings, delistings, outages, policy |
| RSS: CoinDesk, The Block, Blockworks, Decrypt, Cointelegraph, CryptoSlate, Bitcoin Magazine | Headlines (title and link only) |
| Google News, r/CryptoCurrency, Bluesky (curated) | Early signals, weighted low |
| CryptoPanic (optional free key) | Per-coin news aggregation |
| alternative.me | Fear & Greed index |
| Your `calendar.json` | CPI, FOMC and other high-impact events |

TradingView has no official data API, so this project never scrapes it. Use TradingView to *view* the plan.

## Project layout

```
ta_advisor/
  data/       binance.py, bybit.py, sentiment_feeds.py, demo.py   (swap sources freely)
  news/       sources.py, parsers.py, tagging.py, store.py, hub.py (real-time news)
  engines/    levels.py, fib.py, ta.py, derivatives.py, sentiment.py, regime.py
  methods/    registry.py, builtin.py                             (chart methods live here)
  scoring/    scorer.py, vetoes.py
  risk/       sizing.py, exchange_filters.py
  api/        app.py, schemas.py
  planner.py  the pipeline: analyze -> score -> size -> card
docs/         concept.pdf, method-rules.md, adding-a-method.md
tests/        59 tests, including the worked SOL plan from the concept
```

## Tested against a real plan

The test suite rebuilds the worked example from the concept document: a SOL long after a crash from 74.2 to 51.8.
The engine finds the 55.8-56.3 S/R channel, the stop under the wick lows at 53.8, the Fibonacci targets at
60.36 / 63.0 / 65.64, invalidation at 51.8, the breakout trigger at 58.5, and a liquidation price of about 45.1 at 5x.

```bash
pytest -q
```

## Roadmap

- [x] Data core: Binance/Bybit market data, exchange filters, RSS, Fear & Greed
- [x] TA engine with pluggable chart methods, sizing with minimum and liquidation checks
- [x] Scoring, vetoes and plain-English reasons
- [x] Real-time news hub: trusted sources, dedupe, corroboration, breaking alerts, live stream
- [ ] Liquidation WebSocket collector and local time-series store
- [ ] FinBERT / CryptoBERT sentiment adapter and optional LLM summaries
- [ ] Back-test lab on 2-3 years of candles and funding
- [ ] Telegram alerts (`/plan SOL`, `/size 56 53.8`) and a trade journal
- [ ] Web dashboard with TradingView widget and Lightweight Charts

## Non-goals

No automatic order placement, no copy trading, no trade or withdrawal API keys stored anywhere, and no promise of profit.

## License

[MIT](LICENSE). Built by vivek.
