"""The chart-method registry: the place to teach the advisor new analysis.

A *method* is one rule a trader looks for on a chart ("price is retesting an
S/R channel", "long lower wicks at support"). Each method is a plain function
that receives a :class:`ChartContext` and returns :class:`Evidence` with the
points it earned, out of its weight, plus a one-line reason.

Adding a method takes three steps (see docs/adding-a-method.md):

    from ta_advisor.methods import chart_method, ChartContext
    from ta_advisor.models import Evidence

    @chart_method("ema_bounce", weight=10, description="Bounce off the 21 EMA")
    def ema_bounce(ctx: ChartContext) -> Evidence:
        ...
        return ctx.evidence(points, "Bounced cleanly off the 21 EMA")

The technicals score is the sum of earned points divided by the sum of the
weights of every active method, scaled to 0-100. So adding a method never
breaks the others: it just becomes part of the total.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from ..models import Evidence

MethodFn = Callable[["ChartContext"], Evidence | None]  # noqa: F821


@dataclass(frozen=True)
class MethodSpec:
    name: str
    weight: float
    description: str
    fn: MethodFn
    enabled_by_default: bool = True


_REGISTRY: dict[str, MethodSpec] = {}


def chart_method(name: str, weight: float, description: str = "", enabled: bool = True):
    """Decorator that registers a chart method."""

    def wrap(fn: MethodFn) -> MethodFn:
        if name in _REGISTRY:
            raise ValueError(f"chart method '{name}' is already registered")
        if weight <= 0:
            raise ValueError("weight must be positive")
        _REGISTRY[name] = MethodSpec(name, float(weight), description or (fn.__doc__ or "").strip(), fn, enabled)
        return fn

    return wrap


def unregister(name: str) -> None:
    _REGISTRY.pop(name, None)


def all_methods() -> list[MethodSpec]:
    return list(_REGISTRY.values())


def get_method(name: str) -> MethodSpec:
    try:
        return _REGISTRY[name]
    except KeyError:
        raise KeyError(f"unknown chart method '{name}'. Known: {', '.join(sorted(_REGISTRY))}") from None


def active_methods(names: Iterable[str] | None = None) -> list[MethodSpec]:
    if names is None:
        return [m for m in _REGISTRY.values() if m.enabled_by_default]
    return [get_method(n) for n in names]
