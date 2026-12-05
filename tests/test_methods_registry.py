"""Teaching the advisor a new chart method must be a few lines and never break others."""

import pytest

from ta_advisor.engines.ta import analyze
from ta_advisor.methods import all_methods, chart_method, unregister
from ta_advisor.models import Direction


@pytest.fixture
def custom_method():
    @chart_method("test_always_yes", weight=20, description="Test method")
    def always_yes(ctx):
        return ctx.evidence(20, "Always present")

    yield "test_always_yes"
    unregister("test_always_yes")


def test_builtin_weights_sum_to_100():
    assert sum(m.weight for m in all_methods()) == 100


def test_new_method_joins_the_score(sol_candles, custom_method):
    base = analyze(sol_candles, Direction.LONG, method_names=[m.name for m in all_methods() if m.name != custom_method])
    with_new = analyze(sol_candles, Direction.LONG)
    assert any(e.method == custom_method and e.points == 20 for e in with_new.evidence)
    # 100-point base plus a perfect 20-point method: score moves toward 100, never above it.
    assert with_new.score == pytest.approx((base.score + 20) / 120 * 100, abs=0.2)


def test_points_are_capped_at_weight(sol_candles):
    @chart_method("test_greedy", weight=5)
    def greedy(ctx):
        return ctx.evidence(999, "too many points")

    try:
        r = analyze(sol_candles, Direction.LONG, method_names=["test_greedy"])
        assert r.evidence[0].points == 5 and r.score == 100
    finally:
        unregister("test_greedy")


def test_duplicate_names_rejected():
    with pytest.raises(ValueError):
        chart_method("sr_retest", weight=1)(lambda ctx: None)


def test_pick_a_subset_of_methods(sol_candles):
    r = analyze(sol_candles, Direction.LONG, method_names=["sr_retest", "wick_rejection"])
    assert [e.method for e in r.evidence] == ["sr_retest", "wick_rejection"]
