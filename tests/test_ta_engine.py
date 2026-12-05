"""The TA engine must reproduce the worked SOL plan from the concept (section 06)."""

import pytest

from ta_advisor.engines.levels import last_swing, sr_channels
from ta_advisor.engines.ta import analyze
from ta_advisor.models import Direction


def test_channels_include_the_retested_support(sol_candles):
    chans = [(c.low, c.high) for c in sr_channels(sol_candles)]
    assert (55.8, 56.3) in chans
    assert (57.9, 58.5) in chans


def test_swing_is_the_crash_from_74_2_to_51_8(sol_candles):
    s = last_swing(sol_candles)
    assert (s.high, s.low) == (74.2, 51.8)
    assert s.is_down_move


def test_long_plan_matches_section_06(sol_candles):
    plan = analyze(sol_candles, Direction.LONG).plan
    assert (plan.entry_low, plan.entry_high) == (55.8, 56.3)
    assert plan.stop == pytest.approx(53.8)
    targets = [t for _, t in plan.targets]
    assert targets == pytest.approx([60.36, 63.0, 65.64], abs=0.01)
    assert plan.invalidation == 51.8
    assert plan.alt_trigger == 58.5
    # R:R measured from the 56.0 mid-entry in the spec: 2.0 / 3.2 / 4.3
    rr = [(t - 56.0) / (56.0 - 53.8) for t in targets]
    assert rr == pytest.approx([2.0, 3.2, 4.3], abs=0.1)


def test_long_scores_well_and_explains_every_point(sol_candles):
    r = analyze(sol_candles, Direction.LONG)
    assert r.score >= 60
    assert sum(e.max_points for e in r.evidence) == 100
    assert all(e.reason for e in r.evidence)


def test_no_short_plan_when_there_is_no_support_below(sol_candles):
    r = analyze(sol_candles, Direction.SHORT)
    assert r.plan is None and r.score == 0
