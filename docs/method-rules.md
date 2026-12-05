# Method rules (phase 0: capture the author's method)

This file records the exact rules the TA engine encodes, taken from the
worked SOL plan of 5 December 2026. When a rule changes, change it here and in
the matching method in `ta_advisor/methods/builtin.py`, then add a test case.

| Step | Rule | Where in code |
| --- | --- | --- |
| Structure | Swing high = highest high in the last 200 bars; swing low = lowest low after it | `engines/levels.py: last_swing` |
| Support | SRchannel logic: pivot period 10, high/low source, channel width 5% of the 300-bar range | `engines/levels.py: sr_channels` |
| Entry | Limit entry inside the S/R channel price is retesting | `engines/ta.py: draft_plan` |
| Wicks | 2+ long lower wicks into the zone in the last 6 bars = full points | `methods/builtin.py: wick_rejection` |
| Volume | Reaction volume >= 1.8x the 20-bar average = full points | `methods/builtin.py: volume_confirmation` |
| Targets | Fib 0.382 / 0.5 / 0.618 retracements of the swing | `engines/fib.py` |
| Stop | Below the defending wick lows (or just below the channel) | `engines/ta.py: draft_plan` |
| Invalidation | Below the swing low (new low) | `engines/ta.py: draft_plan` |
| Alt trigger | Breakout and hold above the next channel | `engines/ta.py: draft_plan` |
| Size | Isolated margin, liquidation beyond the stop, exchange minimum respected | `risk/sizing.py` |

## Test trades to add

Collect 20 past trades (chart screenshot, entry, stop, targets, outcome) in
`docs/test-trades/` so the engine can be checked against real decisions.
