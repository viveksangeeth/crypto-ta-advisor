"""Sizing table from section 5.3 (SOL, entry 56.0, stop 53.8, $5 minimum)."""

import pytest

from ta_advisor.models import Direction, SymbolFilters
from ta_advisor.risk.sizing import liquidation_price, size_position

F = SymbolFilters(min_notional=5.0, min_qty=0.01, step_size=0.01, maintenance_margin_rate=0.005)


def test_liquidation_at_5x_is_45_1():
    assert liquidation_price(56.0, 5, Direction.LONG, 0.005) == pytest.approx(45.08, abs=0.01)


def test_tiny_account_at_exchange_minimum():
    p = size_position(6.76, 56.0, 53.8, Direction.LONG, filters=F, leverage=5, use_minimum=True, accept_high_risk=True)
    assert p.notional >= 5.0
    assert p.loss_at_stop == pytest.approx(0.20, abs=0.01)
    assert p.actual_risk_pct == pytest.approx(2.9, abs=0.2)
    assert p.margin == pytest.approx(1.0, abs=0.05)
    assert p.status == "ok"


def test_minimum_risk_above_cap_needs_confirmation():
    p = size_position(6.76, 56.0, 53.8, Direction.LONG, filters=F, leverage=5, use_minimum=True)
    assert p.status == "needs_confirmation"
    assert not p.checks["risk_within_cap"]


def test_fifteen_percent_risk_is_flagged():
    p = size_position(6.76, 56.0, 53.8, Direction.LONG, risk_pct=15, filters=F, leverage=5)
    assert p.notional == pytest.approx(25.8, abs=0.1)
    assert p.loss_at_stop == pytest.approx(1.01, abs=0.02)
    assert p.status == "needs_confirmation"


@pytest.mark.parametrize("balance,risk,notional,loss", [(100, 2, 50.9, 2.0), (500, 1, 127, 5.0)])
def test_normal_accounts(balance, risk, notional, loss):
    p = size_position(balance, 56.0, 53.8, Direction.LONG, risk_pct=risk, filters=F)
    assert p.notional == pytest.approx(notional, rel=0.01)
    assert p.loss_at_stop == pytest.approx(loss, rel=0.02)
    assert p.status == "ok"
    assert p.checks["liquidation_beyond_stop"]
    assert p.margin <= balance * 0.5 + 1e-9


def test_minimum_forces_size_up_and_warns():
    p = size_position(20, 56.0, 53.8, Direction.LONG, risk_pct=0.5, filters=F)
    assert p.forced_by_minimum
    assert p.notional >= 5
    assert any("minimum" in w for w in p.warnings)


def test_leverage_that_liquidates_before_the_stop_is_rejected():
    p = size_position(100, 56.0, 53.8, Direction.LONG, risk_pct=1, filters=F, leverage=25)
    assert p.status == "rejected"
    assert not p.checks["liquidation_beyond_stop"]


def test_suggested_leverage_never_exceeds_safe_cap():
    p = size_position(10, 56.0, 53.8, Direction.LONG, risk_pct=2, filters=F)
    assert 1 <= p.leverage <= 5
    assert p.liquidation_price < 53.8


def test_short_is_mirrored():
    p = size_position(100, 56.0, 58.2, Direction.SHORT, risk_pct=2, filters=F, leverage=5)
    assert p.liquidation_price == pytest.approx(56.0 * (1 + 0.2 - 0.005))
    assert p.checks["liquidation_beyond_stop"]


def test_stop_on_wrong_side_raises():
    with pytest.raises(ValueError):
        size_position(100, 56.0, 57.0, Direction.LONG, risk_pct=1)
