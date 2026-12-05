# Teach the advisor a new chart method

The TA engine is a list of small, independent **chart methods**. Each one looks
for a single thing you would look for on a chart and says, in one sentence,
what it saw. Adding your own method takes one file and no changes anywhere else.

## 1. Write the method

Create a file, for example `ta_advisor/methods/my_methods.py`:

```python
from ta_advisor.methods import ChartContext, chart_method


@chart_method("ema21_bounce", weight=10, description="Price bounced off the 21 EMA")
def ema21_bounce(ctx: ChartContext):
    closes = ctx.closes
    k = 2 / 22
    ema = closes[0]
    for c in closes[1:]:
        ema = c * k + ema * (1 - k)

    last = ctx.candles[-1]
    touched = last.low <= ema <= last.close if ctx.is_long else last.high >= ema >= last.close
    if touched:
        return ctx.evidence(10, f"Bounced off the 21 EMA ({ema:.4g})")
    return ctx.evidence(0, "No 21 EMA bounce")
```

Rules of thumb:

- **Weight** is how much the method matters. The built-ins add up to 100.
  Your method's points are added to the total and the score is rescaled, so
  nothing else needs to change.
- Return `ctx.evidence(points, reason)`. Points above the weight are capped.
- Write it for a **long** and mirror it with `ctx.is_long` for shorts.
- Return `None` if the method cannot judge (for example, not enough history).

## 2. Register it

Import the file once in `ta_advisor/methods/__init__.py`:

```python
from . import my_methods  # noqa: F401
```

## 3. Check it

```bash
curl localhost:8000/v1/methods                 # your method is listed
curl "localhost:8000/v1/plan/SOLUSDT?source=demo"   # and shows up under why.technicals
```

Add a test in `tests/` next to `test_methods_registry.py`.

## What a method can read

| `ctx.` | What it is |
| --- | --- |
| `candles`, `closes`, `volumes`, `price` | Closed candles on the trading timeframe |
| `recent` | The last few bars (default 6), where wicks and volume are checked |
| `trend_candles()` | Higher-timeframe candles if supplied, else the same series |
| `channels` | S/R channels from pivots (`low`, `high`, `pivots`, `strength`) |
| `swing` | Last swing high/low, used for Fibonacci and invalidation |
| `plan` | Drafted geometry: `entry_low`, `entry_high`, `stop`, `targets`, `invalidation`, `alt_trigger`, `zone` |
| `atr`, `rsi()` | Volatility and RSI helpers |
| `direction`, `is_long` | The side being evaluated |

## Turn methods on and off per request

```
GET /v1/plan/SOLUSDT?methods=sr_retest,wick_rejection,volume_confirmation
```
