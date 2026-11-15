"""The expected verdict of a variant, computed from the card parameters and realized settings.

No model and no detector is involved. Each typed parameter linked to a variation
dimension is a predicate on that dimension's realized (measured) value::

    realized <comparison> value          e.g. n_deposits >= 3, deposit_amount < 10000
    every amount multiple_of value       e.g. round-dollar wires: multiple_of 100

The verdict is the conjunction: ``fire`` when every predicate holds, ``silent`` when
any fails, ``None`` (undefined) when a predicate cannot be decided. Parameters with no
linked dimension are not varied by the sweep and hold as in the positive.

``days`` parameters are evaluated under their ``semantics`` (``calendar_days`` on the
inclusive calendar span, ``rolling_hours`` on the hours between first and last
posting). When the semantics is missing and the two readings disagree, the predicate
is undefined; when it is set but not confirmed by a person and the readings disagree,
the parameter is *ambiguous*: the verdict follows the card, and the boundary becomes
an edge question for the user.

An *approximate* threshold (R63) has a margin: a realized quantity within ``value ±
margin`` is ``within_margin``, and either result is acceptable there (R64). A verdict
with no clear failure and at least one such check is ``"either"``; ``sweep.judge`` does
not count it as a detector mistake. Firm (and unanswered) thresholds have no margin.
"""

from __future__ import annotations

import operator
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from redflag_sim.cards import Card, Param
from redflag_sim.cards.schema import SEMANTICS, VariationDimension

_OPS: dict[str, Callable[[Any, Any], bool]] = {
    ">=": operator.ge, ">": operator.gt, "<=": operator.le, "<": operator.lt,
    "==": operator.eq, "!=": operator.ne,
}
#: Stats whose "nothing matched" (None) means zero.
_ZERO_WHEN_EMPTY = {"count", "distinct_accounts", "distinct_branches", "distinct_branch_states"}


@dataclass(frozen=True)
class ParamCheck:
    ref: str
    dimension: str
    holds: bool | None
    #: What the other ``days`` reading would say, when it differs from ``holds``.
    alternative: bool | None = None
    #: The span cannot decide: more postings than the minimum count, so a subset may fit.
    indeterminate: bool = False
    reason: str = ""
    #: The realized quantity is inside an approximate threshold's margin: either result is fine.
    within_margin: bool = False


@dataclass(frozen=True)
class Verdict:
    expected: str | None  # "fire" | "silent" | "either" (inside a margin) | None (undefined)
    checks: tuple[ParamCheck, ...]

    @property
    def failing(self) -> tuple[str, ...]:
        return tuple(c.ref for c in self.checks if c.holds is False and not c.indeterminate
                     and not c.within_margin)

    @property
    def within_margin(self) -> tuple[str, ...]:
        return tuple(c.ref for c in self.checks if c.within_margin)

    @property
    def undefined(self) -> tuple[str, ...]:
        return tuple(c.ref for c in self.checks if c.holds is None)

    @property
    def ambiguous(self) -> tuple[str, ...]:
        return tuple(c.ref for c in self.checks if c.alternative is not None)

    @property
    def indeterminate(self) -> bool:
        return self.expected is None and any(c.indeterminate for c in self.checks)


def _compare(op: str, quantity: Any, value: Any) -> bool:
    return _OPS[op](quantity, value)


#: Comparisons a margin applies to (a line with two sides).
_SIDED = (">=", ">", "<=", "<")


def _near(p: Param, quantity: Any) -> bool:
    """Whether ``quantity`` lies within an approximate threshold's margin of its value."""
    margin = p.effective_margin
    if not margin or p.comparison not in _SIDED or not isinstance(quantity, int | float):
        return False
    return abs(quantity - p.value) <= margin + 1e-9


def _amount_quantity(op: str, realized: Any) -> Any:
    """The amount that decides a one-sided amount rule: the smallest for >=/>, the largest for <=/<."""
    lo, hi = (realized if isinstance(realized, list) else (realized, realized))
    return lo if op in (">=", ">") else hi


def _amount_holds(op: str, realized: Any, value: Any) -> bool:
    lo, hi = (realized if isinstance(realized, list) else (realized, realized))
    if op in (">=", ">"):
        return _compare(op, lo, value)
    if op in ("<=", "<"):
        return _compare(op, hi, value)
    if op == "==":
        return lo == hi == value
    return not lo <= value <= hi  # "!=": no posting equals the value


def _multiples_hold(values: list[Any], unit: Any, tolerance: float | None = None) -> bool:
    """Every value is a multiple of ``unit``, or within ``tolerance`` x ``unit`` of one (near round)."""
    step = Decimal(str(unit))
    slack = step * Decimal(str(tolerance or 0))
    for v in values:
        rest = Decimal(str(v)) % step
        if min(rest, step - rest) > slack:
            return False
    return True


def _codes_holds(op: str, realized: Any, value: Any) -> bool:
    codes = realized if isinstance(realized, list) else [realized]
    if op == "==":
        return all(c == value for c in codes)
    if op == "!=":
        return all(c != value for c in codes)
    raise ValueError(f"comparison {op!r} does not apply to codes")


def _days_quantity(semantics: str, d: VariationDimension, realized: Mapping[str, Any]) -> float | None:
    """The realized span in days under one reading (rolling: hours / 24)."""
    if (d.measure or {}).get("stat") != "span_days" or semantics == "calendar_days":
        return realized.get(d.name)
    hours = realized.get(f"{d.name}_hours")
    return None if hours is None else hours / 24


def _days_reading(p: Param, semantics: str, d: VariationDimension, realized: Mapping[str, Any]) -> bool | None:
    if (d.measure or {}).get("stat") == "span_days" and semantics == "rolling_hours":
        hours = realized.get(f"{d.name}_hours")
        return None if hours is None else _compare(p.comparison, hours, p.value * 24)
    days = realized.get(d.name)
    return None if days is None else _compare(p.comparison, days, p.value)


def _check(card: Card, ref: str, d: VariationDimension, realized: Mapping[str, Any]) -> ParamCheck:
    p = card.param(ref)
    stat = (d.measure or {}).get("stat")
    value = realized.get(d.name)
    if value is None and stat in _ZERO_WHEN_EMPTY and d.name in realized:
        value = 0
    if p.unit == "days":
        readings = {s: _days_reading(p, s, d, realized) for s in SEMANTICS["days"]}
        if None in readings.values():
            return ParamCheck(ref, d.name, None, reason=f"{d.name} was not measured")
        chosen = (p.semantics,) if p.semantics is not None else SEMANTICS["days"]
        if all(_near(p, _days_quantity(s, d, realized)) for s in chosen):
            return ParamCheck(ref, d.name, readings[chosen[0]], within_margin=True,
                              reason="inside the threshold's margin")
        if p.semantics is None:
            if len(set(readings.values())) > 1:
                return ParamCheck(ref, d.name, None, alternative=readings["rolling_hours"],
                                  reason="calendar days and rolling hours disagree")
            return ParamCheck(ref, d.name, readings["calendar_days"])
        holds = readings[p.semantics]
        other = next(r for s, r in readings.items() if s != p.semantics)
        alternative = other if other != holds and not p.confirmed else None
        return ParamCheck(ref, d.name, holds, alternative=alternative)
    if value is None:
        return ParamCheck(ref, d.name, None, reason=f"{d.name} was not measured")
    if p.comparison == "multiple_of":
        values = realized.get(f"{d.name}_values")
        if values is None and isinstance(value, list):  # only min and max are known: cannot decide
            return ParamCheck(ref, d.name, None, reason=f"{d.name}: the individual amounts were not measured")
        return ParamCheck(ref, d.name, _multiples_hold(values if values is not None else [value], p.value,
                                                       p.tolerance))
    if stat == "amount" or p.unit == "usd":
        holds = _amount_holds(p.comparison, value, p.value)
        near = p.comparison in _SIDED and _near(p, _amount_quantity(p.comparison, value))
        return ParamCheck(ref, d.name, holds, within_margin=near)
    if stat == "codes" or p.unit in ("code", "state"):
        return ParamCheck(ref, d.name, _codes_holds(p.comparison, value, p.value))
    return ParamCheck(ref, d.name, _compare(p.comparison, value, p.value), within_margin=_near(p, value))


def minimum_counts(card: Card, span: VariationDimension) -> list[tuple[VariationDimension, int]]:
    """Count dimensions that count the same postings as ``span``, with their smallest qualifying count.

    Shared by the sweep (which pins them there when it varies the span) and the oracle
    (which cannot judge a failed span when more postings than that minimum exist).
    """
    code = (span.measure or {}).get("code")
    out = []
    for d in card.variation_dimensions:
        if (d.measure or {}).get("stat") != "count" or (d.measure or {}).get("code") != code:
            continue
        for ref in d.params:
            p = card.param(ref)
            if p.comparison in (">=", ">"):
                out.append((d, int(p.value) if p.comparison == ">=" else int(p.value) + 1))
    return out


def _count_exceeds_minimum(card: Card, span: VariationDimension, realized: Mapping[str, Any]) -> bool:
    """Whether more postings were measured than a minimum-count parameter needs.

    Then a failed span check over *all* postings does not show that no qualifying
    subset fits inside the window, so the variant cannot be judged by the oracle.
    """
    return any((realized.get(d.name) or 0) > minimum for d, minimum in minimum_counts(card, span))


def expected_verdict(card: Card, realized: Mapping[str, Any]) -> Verdict:
    """The verdict the card implies for a variant with these realized settings."""
    checks = []
    for d in card.variation_dimensions:
        for ref in d.params:
            check = _check(card, ref, d, realized)
            if (
                check.holds is False
                and not check.within_margin
                and (d.measure or {}).get("stat") == "span_days"
                and _count_exceeds_minimum(card, d, realized)
            ):
                check = ParamCheck(ref, d.name, False, alternative=check.alternative, indeterminate=True,
                                   reason="more postings than the minimum; a subset may fit the window")
            checks.append(check)
    # A round-amount rule constrains every amount a variant changes, even when no dimension
    # varies the rule itself (e.g. "a multiple of $100" while the sweep varies the amount).
    linked = {ref for d in card.variation_dimensions for ref in d.params}
    for ref in card.param_refs():
        p = card.param(ref)
        if ref in linked or p.comparison != "multiple_of" or p.unit != "usd":
            continue
        for d in card.variation_dimensions:
            if (d.measure or {}).get("stat") == "amount" and d.name in realized:
                checks.append(_check(card, ref, d, realized))
    verdict = Verdict(None, tuple(checks))
    if verdict.failing:
        return Verdict("silent", verdict.checks)
    if any((c.holds is None or c.indeterminate) and not c.within_margin for c in checks):
        return verdict
    if verdict.within_margin:
        return Verdict("either", verdict.checks)
    return Verdict("fire", verdict.checks)


def margin_hits(card: Card, realized: Mapping[str, Any]) -> tuple[str, ...]:
    """Approximate thresholds whose margin these realized settings fall inside.

    Stage B must not label an episode with such settings (R64): its ground truth is
    ambiguous by the card's own definition.
    """
    return expected_verdict(card, realized).within_margin
