from datetime import timedelta

from fastapi.testclient import TestClient

from ta_advisor.api.app import app
from ta_advisor.data import demo
from ta_advisor.risk.exchange_filters import from_binance_exchange_info

client = TestClient(app)


def test_health_says_it_never_places_orders():
    r = client.get("/health").json()
    assert r["status"] == "ok" and r["places_orders"] is False
    assert "Not financial" in r["disclaimer"]


def test_methods_listed():
    names = {m["name"] for m in client.get("/v1/methods").json()["methods"]}
    assert {"sr_retest", "wick_rejection", "room_to_target"} <= names


def test_demo_plan():
    r = client.get("/v1/plan/SOLUSDT", params={"source": "demo", "balance": 100, "risk_pct": 2})
    assert r.status_code == 200, r.text
    card = r.json()
    assert card["plan"]["entry_zone"] == [55.8, 56.3]
    assert [t["price"] for t in card["plan"]["targets"]] == [60.357, 63.0, 65.643]
    assert card["sizing"]["liquidation_price"] < card["plan"]["stop"]
    assert card["disclaimer"]


def test_post_plan_with_own_candles_and_context():
    candles = demo.sol_candles()
    rows = [[c.open_time.timestamp() * 1000, c.open, c.high, c.low, c.close, c.volume] for c in candles]
    now = candles[-1].open_time + timedelta(hours=4)
    body = {
        "symbol": "SOLUSDT", "interval": "4h", "candles": rows,
        "derivatives": {"funding_rate": -0.0001},
        "headlines": [{"title": "Solana rally", "source": "CoinDesk", "published_at": now.isoformat(), "coins": ["SOL"]}],
        "regime": {"fear_greed": 15},
        "filters": {"min_notional": 5, "step_size": 0.01, "tick_size": 0.01},
        "account": {"balance": 100, "risk_pct": 1},
    }
    r = client.post("/v1/plan", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["direction"] == "long"


def test_size_endpoint():
    r = client.post("/v1/size", json={"balance": 100, "entry": 56, "stop": 53.8, "risk_pct": 2, "source": "demo", "symbol": "SOLUSDT"})
    body = r.json()
    assert r.status_code == 200
    assert abs(body["notional"] - 50.9) < 0.6
    assert body["disclaimer"]


def test_size_rejects_bad_stop():
    assert client.post("/v1/size", json={"balance": 100, "entry": 56, "stop": 60}).status_code == 422


def test_fib_endpoint():
    lv = client.post("/v1/fib", json={"high": 74.2, "low": 51.8}).json()["levels"]
    assert round(lv["0.382"], 2) == 60.36 and lv["0.5"] == 63.0 and round(lv["0.618"], 2) == 65.64


def test_levels_demo():
    r = client.get("/v1/levels/SOLUSDT", params={"source": "demo"}).json()
    assert {"low": 55.8, "high": 56.3} in [{"low": c["low"], "high": c["high"]} for c in r["channels"]]


def test_binance_filter_parsing():
    info = {"symbols": [{"symbol": "SOLUSDT", "maintMarginPercent": "2.5000", "filters": [
        {"filterType": "PRICE_FILTER", "tickSize": "0.0100"},
        {"filterType": "LOT_SIZE", "minQty": "0.01", "stepSize": "0.01"},
        {"filterType": "MIN_NOTIONAL", "notional": "5"},
    ]}]}
    f = from_binance_exchange_info(info, "solusdt")
    assert (f.min_notional, f.min_qty, f.step_size, f.tick_size) == (5.0, 0.01, 0.01, 0.01)
