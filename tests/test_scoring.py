from datetime import timedelta

from ta_advisor.config import Thresholds, Weights
from ta_advisor.data import demo
from ta_advisor.engines import derivatives, regime, sentiment
from ta_advisor.models import DerivativesSnapshot, Direction, Headline, MacroEvent, RegimeInputs
from ta_advisor.planner import AccountInputs, MarketContext, base_coin, build_card
from ta_advisor.scoring.scorer import combine
from ta_advisor.scoring.vetoes import Veto


def test_weights_and_tiers():
    w, t = Weights(), Thresholds()
    strong = combine({"technicals": 80, "derivatives": 70, "sentiment": 60, "regime": 60}, w, t, [])
    assert strong.score == 0.45 * 80 + 0.25 * 70 + 0.20 * 60 + 0.10 * 60
    assert strong.tier == "strong_setup"
    watch = combine({"technicals": 55, "derivatives": 60, "sentiment": 55, "regime": 50}, w, t, [])
    assert watch.tier == "watch"
    weak_ta = combine({"technicals": 45, "derivatives": 100, "sentiment": 100, "regime": 100}, w, t, [])
    assert weak_ta.tier == "no_signal"  # TA gate: charts decide where to act
    vetoed = combine({"technicals": 90, "derivatives": 90, "sentiment": 90, "regime": 90}, w, t, [Veto("x", "y")])
    assert vetoed.tier == "vetoed"


def test_confidence_drops_when_news_disagrees_with_chart():
    r = combine({"technicals": 85, "derivatives": 70, "sentiment": 15, "regime": 30}, Weights(), Thresholds(), [])
    assert r.confidence == "low"


def test_derivatives_mirror_for_shorts():
    snap = DerivativesSnapshot(funding_rate=-0.0001)
    long_s, _ = derivatives.score(snap, Direction.LONG, 56)
    short_s, _ = derivatives.score(snap, Direction.SHORT, 56)
    assert long_s > 50 > short_s or long_s > short_s


def test_extreme_positive_funding_hurts_longs():
    s, ev = derivatives.score(DerivativesSnapshot(funding_rate=0.001), Direction.LONG, 56)
    assert s < 50 and "crowded" in ev[0].reason


def test_keyword_classifier():
    clf = sentiment.KeywordClassifier()
    assert clf.classify("Exchange hacked, $40M drained")[0] == "bearish"
    assert clf.classify("SEC approves spot ETF")[0] == "bullish"
    assert clf.classify("Bitcoin trades sideways")[0] == "neutral"


def test_sentiment_decays_with_age(now):
    fresh = [Headline("Solana rally continues", "CoinDesk", now - timedelta(hours=1), ("SOL",))]
    old = [Headline("Solana rally continues", "CoinDesk", now - timedelta(hours=20), ("SOL",)),
           Headline("Solana network outage halts blocks", "CoinDesk", now - timedelta(hours=1), ("SOL",))]
    assert sentiment.score(fresh, "SOL", Direction.LONG, now)[0] > 50
    assert sentiment.score(old, "SOL", Direction.LONG, now)[0] < 50


def test_regime_extreme_fear_supports_longs(now):
    s, _ = regime.score(RegimeInputs(fear_greed=10), Direction.LONG, "SOL", now)
    assert s > 50


def _card(sol_candles, now, **market_kw):
    market = MarketContext(demo.sol_derivatives(now), demo.sol_headlines(now), demo.sol_regime(), demo.SOL_FILTERS)
    for k, v in market_kw.items():
        setattr(market, k, v)
    return build_card("SOLUSDT", "4h", sol_candles, market, AccountInputs(balance=100, risk_pct=2), now=now)


def test_full_card_is_a_strong_long(sol_candles, now):
    card = _card(sol_candles, now)
    assert card["direction"] == "long"
    assert card["tier"] == "strong_setup", card["vetoes"]
    assert card["plan"]["stop"] == 53.8
    assert card["sizing"]["status"] == "ok"
    assert "not financial" in card["disclaimer"].lower()


def test_macro_event_vetoes(sol_candles, now):
    reg = demo.sol_regime()
    reg.macro_events = [MacroEvent("US CPI", now + timedelta(minutes=60))]
    card = _card(sol_candles, now, regime=reg)
    assert card["tier"] == "vetoed"
    assert card["vetoes"][0]["code"] == "macro_event"


def test_negative_coin_headline_vetoes(sol_candles, now):
    heads = demo.sol_headlines(now) + [Headline("Solana DEX exploited for $30M", "The Block", now - timedelta(hours=1), ("SOL",))]
    card = _card(sol_candles, now, headlines=heads)
    assert any(v["code"] == "coin_shock" for v in card["vetoes"])


def test_stale_data_vetoes(sol_candles, now):
    market = MarketContext(demo.sol_derivatives(now), [], demo.sol_regime(), demo.SOL_FILTERS)
    card = build_card("SOLUSDT", "4h", sol_candles, market, now=now + timedelta(hours=12))
    assert any(v["code"] == "stale_data" for v in card["vetoes"])


def test_cooldown_after_three_losses(sol_candles, now):
    market = MarketContext(demo.sol_derivatives(now), [], demo.sol_regime(), demo.SOL_FILTERS)
    card = build_card("SOLUSDT", "4h", sol_candles, market, AccountInputs(consecutive_losses=3), now=now)
    assert any(v["code"] == "cooldown" for v in card["vetoes"])


def test_base_coin():
    assert base_coin("SOLUSDT.P") == "SOL"
    assert base_coin("ethusdc") == "ETH"
