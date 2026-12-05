"""Position sizing for small futures accounts (spec section 05).

    stop_dist %  = |entry - stop| / entry
    notional     = (account x risk %) / stop_dist %
    margin       = notional / leverage
    liq (long)   = entry x (1 - 1/leverage + maintenance_margin_rate)
    liq (short)  = entry x (1 + 1/leverage - maintenance_margin_rate)

Leverage is derived from the stop, never chosen first: the suggestion is the
lowest leverage that keeps margin under half the balance, capped so the
liquidation price stays well beyond the stop. Higher leverage only shrinks
margin; it never increases the planned loss.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

from ..config import RiskSettings
from ..models import Direction, SymbolFilters


@dataclass
class SizePlan:
    status: str                    # ok | needs_confirmation | rejected
    direction: str
    entry: float
    stop: float
    stop_distance_pct: float
    requested_risk_pct: float
    actual_risk_pct: float
    quantity: float
    notional: float
    leverage: int
    margin: float
    liquidation_price: float
    loss_at_stop: float
    est_fees: float
    forced_by_minimum: bool
    checks: dict[str, bool]
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def _round_step(qty: float, step: float, up: bool) -> float:
    if step <= 0:
        return qty
    n = qty / step
    n = math.ceil(n - 1e-9) if up else math.floor(n + 1e-9)
    decimals = max(0, -int(math.floor(math.log10(step)))) if step < 1 else 0
    return round(n * step, decimals)


def liquidation_price(entry: float, leverage: float, direction: Direction, mmr: float) -> float:
    if direction is Direction.LONG:
        return entry * (1 - 1 / leverage + mmr)
    return entry * (1 + 1 / leverage - mmr)


def max_safe_leverage(stop_dist: float, mmr: float, safety: float) -> int:
    """Highest leverage whose liquidation sits `safety` x the stop distance away."""
    return max(1, int(1 / (safety * stop_dist + mmr)))


def size_position(
    account: float,
    entry: float,
    stop: float,
    direction: Direction,
    risk_pct: float | None = None,
    filters: SymbolFilters | None = None,
    leverage: int | None = None,
    use_minimum: bool = False,
    accept_high_risk: bool = False,
    cfg: RiskSettings | None = None,
) -> SizePlan:
    cfg = cfg or RiskSettings()
    f = filters or SymbolFilters()
    if account <= 0 or entry <= 0 or stop <= 0:
        raise ValueError("account, entry and stop must be positive")
    if (direction is Direction.LONG and stop >= entry) or (direction is Direction.SHORT and stop <= entry):
        raise ValueError("stop must be below entry for a long and above entry for a short")

    stop_dist = abs(entry - stop) / entry
    requested = cfg.default_risk_pct if risk_pct is None else risk_pct
    warnings: list[str] = []

    target_notional = 0.0 if use_minimum else account * requested / 100 / stop_dist
    qty = _round_step(target_notional / entry, f.step_size, up=False)
    min_qty_needed = max(f.min_notional / entry, f.min_qty)
    forced = False
    if qty < min_qty_needed or qty * entry < f.min_notional:
        qty = _round_step(min_qty_needed, f.step_size, up=True)
        forced = not use_minimum
        if forced:
            warnings.append(
                f"Exchange minimum ({f.min_notional:g} USDT notional) is larger than your planned size: "
                "the smallest legal position risks more than you asked."
            )
    notional = qty * entry
    loss = notional * stop_dist
    fees = notional * cfg.taker_fee_pct / 100 * 2
    actual_risk = loss / account * 100

    safe_cap = min(cfg.max_leverage, max_safe_leverage(stop_dist, f.maintenance_margin_rate, cfg.liq_safety_multiple))
    if leverage is None:
        needed = math.ceil(notional / (account * cfg.max_margin_fraction) - 1e-9)
        leverage = max(1, min(needed, safe_cap))
    elif leverage > safe_cap:
        warnings.append(f"{leverage}x puts liquidation close to the stop; {safe_cap}x or lower is safer.")

    margin = notional / leverage
    liq = liquidation_price(entry, leverage, direction, f.maintenance_margin_rate)
    liq_ok = liq < stop if direction is Direction.LONG else liq > stop

    checks = {
        "meets_exchange_minimum": notional + 1e-9 >= f.min_notional and qty + 1e-12 >= f.min_qty,
        "liquidation_beyond_stop": liq_ok,
        "margin_within_balance": margin <= account,
        "risk_within_cap": actual_risk <= cfg.max_risk_pct + 1e-9,
    }

    if not liq_ok:
        status = "rejected"
        warnings.append("Liquidation would trigger before the stop. Lower the leverage.")
    elif not checks["margin_within_balance"]:
        status = "rejected"
        warnings.append("Margin is larger than the account balance.")
    elif not checks["risk_within_cap"] and not accept_high_risk:
        status = "needs_confirmation"
        warnings.append(
            f"Risk {actual_risk:.1f}% is above the {cfg.max_risk_pct:g}% cap. "
            "Set accept_high_risk=true only if you consciously accept it."
        )
    else:
        status = "ok"
    if fees > loss * 0.1:
        warnings.append(f"Fees (~${fees:.2f} round trip) are a large share of this small trade.")

    return SizePlan(
        status=status,
        direction=direction.value,
        entry=entry,
        stop=stop,
        stop_distance_pct=round(stop_dist * 100, 3),
        requested_risk_pct=0.0 if use_minimum else requested,
        actual_risk_pct=round(actual_risk, 2),
        quantity=qty,
        notional=round(notional, 4),
        leverage=leverage,
        margin=round(margin, 4),
        liquidation_price=round(liq, 6),
        loss_at_stop=round(loss, 4),
        est_fees=round(fees, 4),
        forced_by_minimum=forced,
        checks=checks,
        warnings=warnings,
    )
