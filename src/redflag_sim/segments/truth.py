"""True profiles: the exact facts of one customer, drawn by code from a segment template.

A true profile is the answer key's account of who a customer is (R90, R93). It is drawn from
named draws ``"{key}/fact/{setting}"``, so the same seed and key give the same customer, and
it is drawn **jointly** so every profile is feasible with every fact inside its range:

- revenue (or income) first;
- receipt shares drawn inside their ranges, then normalised with bounds (the shortfall or
  excess is shared out in proportion to each share's room), so they stay inside their ranges
  and sum to 1;
- each cost drawn inside its range, below what the budget (``COST_CAP`` of revenue) leaves
  once the lowest values of the costs still to draw are set aside;
- an opening balance of two to three months of costs.

``validate_template`` refuses a template whose lowest costs or receipt shares can't fit, so a
valid template always draws; an invalid one raises ``TrueProfileError`` instead of bending a fact.

Facts hold every setting the template names plus derived figures the activity needs
(``DERIVED_FACTS``). Settings the template leaves out are zero (no activity), the first
choice, or a few years of account age.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from redflag_sim.segments.vocabulary import (
    ATM_MEAN,
    BUSINESS,
    CARD_PURCHASE_FLOOR,
    COST_CAP,
    COUNTRIES,
    INDIVIDUAL,
    INDUSTRIES,
    OCCUPATIONS,
    PAYROLL_PER_EMPLOYEE,
    RECEIPT_SHARE_KEYS,
    SETTINGS,
    SUPPLIER_SPEND,
    WIRE_AMOUNT,
    WIRE_OUT_SHARE,
    Range,
)
from redflag_sim.world.draws import Choice, IntRange, Uniform

if TYPE_CHECKING:
    from redflag_sim.segments.template import SegmentTemplate
    from redflag_sim.world.core import World

FactValue = float | int | str | tuple[str, ...]

__all__ = [
    "ATM_MEAN", "COST_CAP", "WIRE_OUT_SHARE", "TrueProfile", "TrueProfileError", "draw_true_profile",
]

#: Card spending as a share of income.
CARD_SPEND = Range(0.15, 0.30)
#: Opening balance in months of costs.
OPENING_MONTHS = Range(2.0, 3.0)
#: Account age when the template has no setting for it.
DEFAULT_YEARS = Range(1.0, 10.0)

DERIVED_FACTS: dict[str, frozenset[str]] = {
    BUSINESS: frozenset({"monthly_payroll", "monthly_supplier_payments", "foreign_suppliers", "opening_balance"}),
    INDIVIDUAL: frozenset({"monthly_card_spend", "foreign_wire_amount", "opening_balance"}),
}
_COUNT_KEYS = frozenset({"employees", "regular_suppliers", "foreign_suppliers", "card_purchases_per_month",
                         "atm_withdrawals_per_month", "check_deposits_per_month", "foreign_wires_per_year"})


class TrueProfileError(ValueError):
    """A true profile that is malformed: unknown facts, bad values or words outside the vocabulary."""


@dataclass(frozen=True)
class TrueProfile:
    profile_id: str
    segment_id: str
    template_version: int
    customer_type: str
    industry: str
    facts: Mapping[str, FactValue]

    def __post_init__(self) -> None:
        if self.customer_type not in (INDIVIDUAL, BUSINESS):
            raise TrueProfileError(f"customer_type must be individual or business, got {self.customer_type!r}")
        allowed = INDUSTRIES if self.customer_type == BUSINESS else OCCUPATIONS
        if self.industry not in allowed:
            raise TrueProfileError(f"industry {self.industry!r} is not in the vocabulary for {self.customer_type} customers")
        if not (isinstance(self.profile_id, str) and self.profile_id.isalnum()):
            raise TrueProfileError(f"profile_id must be an opaque token, got {self.profile_id!r}")
        known = {k for k, s in SETTINGS.items() if self.customer_type in s.customer_types}
        known |= DERIVED_FACTS[self.customer_type]
        facts: dict[str, FactValue] = {}
        for key, value in self.facts.items():
            if key not in known:
                raise TrueProfileError(f"unknown fact for a {self.customer_type} profile: {key}")
            facts[key] = _fact(key, value)
        object.__setattr__(self, "facts", MappingProxyType(facts))

    def __hash__(self) -> int:
        return hash((self.profile_id, self.segment_id, self.template_version))

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile_id": self.profile_id, "segment_id": self.segment_id,
            "template_version": self.template_version, "customer_type": self.customer_type,
            "industry": self.industry,
            "facts": {k: list(v) if isinstance(v, tuple) else v for k, v in sorted(self.facts.items())},
        }

    @classmethod
    def from_dict(cls, data: Any) -> TrueProfile:
        if not isinstance(data, Mapping):
            raise TrueProfileError("a true profile must be a mapping")
        try:
            facts = data["facts"]
            if not isinstance(facts, Mapping):
                raise TrueProfileError("a true profile's facts must be a mapping")
            return cls(
                profile_id=str(data["profile_id"]), segment_id=str(data["segment_id"]),
                template_version=int(data["template_version"]), customer_type=str(data["customer_type"]),
                industry=str(data["industry"]), facts=dict(facts),
            )
        except KeyError as exc:
            raise TrueProfileError(f"a true profile needs {exc.args[0]}") from None


def _fact(key: str, value: Any) -> FactValue:
    if key == "foreign_countries":
        if isinstance(value, str) or not isinstance(value, list | tuple):
            raise TrueProfileError("foreign_countries must be a list of country codes")
        bad = [c for c in value if c not in COUNTRIES]
        if bad:
            raise TrueProfileError(f"foreign_countries holds unknown country codes: {bad}")
        return tuple(value)
    setting = SETTINGS.get(key)
    if setting is not None and setting.kind == "choice":
        if value not in setting.choices:
            raise TrueProfileError(f"{key} must be one of {', '.join(setting.choices)}, got {value!r}")
        return str(value)
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value) or value < 0:
        raise TrueProfileError(f"{key} must be a non-negative number, got {value!r}")
    return int(value) if key in _COUNT_KEYS else float(value)


# ------------------------------------------------------------------ drawing
class _Drawer:
    def __init__(self, world: World, template: SegmentTemplate, key: str) -> None:
        self.world, self.template, self.key = world, template, key

    def name(self, setting: str) -> str:
        return f"{self.key}/fact/{setting}"

    def range(self, setting: str, default: Range | None = None) -> Range:
        value = self.template.settings.get(setting)
        return value if isinstance(value, Range) else (default or Range(0, 0))

    def uniform(self, setting: str, low: float, high: float, digits: int = 2) -> float:
        value = self.world.draw(self.name(setting), Uniform(low, max(low, high)))
        return min(max(round(value, digits), low), max(low, high))

    def count(self, setting: str, low: float, high: float) -> int:
        lo, hi = math.ceil(low - 1e-9), math.floor(high + 1e-9)
        if lo > hi:
            raise TrueProfileError(
                f"{SETTINGS[setting].label}: no whole number fits between {low:g} and {high:g} within the "
                "template's ranges and its cost limit; the template should not have passed validation")
        return int(self.world.draw(self.name(setting), IntRange(lo, hi)))

    def choice(self, setting: str) -> str:
        options = self.template.settings.get(setting) or SETTINGS[setting].choices[:1]
        return str(self.world.draw(self.name(setting), Choice(tuple(options))))

    def countries(self) -> tuple[str, ...]:
        options = tuple(self.template.settings.get("foreign_countries") or ())
        if not options:
            return ()
        order = sorted(options, key=lambda c: self.world.draw(self.name(f"foreign_countries/{c}"), Uniform(0, 1)))
        k = int(self.world.draw(self.name("foreign_countries"), IntRange(1, min(3, len(order)))))
        return tuple(sorted(order[:k]))


def _cents(x: float) -> float:
    return round(max(x, 0.0), 2)


def draw_true_profile(world: World, template: SegmentTemplate, key: str) -> TrueProfile:
    """Draw one customer's true profile from ``template`` with named draws under ``key``.

    Raises ``TrueProfileError`` for a template ``validate_template`` would refuse (costs or
    receipt shares that can't fit, foreign activity without countries).
    """
    d = _Drawer(world, template, key)
    if template.customer_type == BUSINESS:
        facts, years_key, foreign = _business(d), "years_trading", "foreign_supplier_share"
    else:
        facts, years_key, foreign = _individual(d), "years_as_customer", "foreign_wires_per_year"
    years = d.range(years_key, DEFAULT_YEARS)
    facts[years_key] = d.uniform(years_key, years.low, years.high, 1)
    facts["foreign_countries"] = d.countries()
    if facts[foreign] and not facts["foreign_countries"]:
        raise TrueProfileError(f"{SETTINGS[foreign].label} is above zero but the template names no country")
    return TrueProfile(
        profile_id=world.draws.token(f"{key}/profile_id", 12),
        segment_id=template.segment_id,
        template_version=template.version,
        customer_type=template.customer_type,
        industry=str(world.draw(d.name("industry"), Choice(tuple(template.industries)))),
        facts=facts,
    )


def bounded_shares(ranges: Mapping[str, Range], drawn: Mapping[str, float]) -> dict[str, float]:
    """Shares inside their ``ranges`` that sum to 1, as close to ``drawn`` as the bounds allow.

    The shortfall (or excess) is shared out in proportion to each share's room up to its high
    (or down to its low), so no share leaves its range. Requires sum(lows) <= 1 <= sum(highs).
    """
    lows, highs = sum(r.low for r in ranges.values()), sum(r.high for r in ranges.values())
    if lows > 1 + 1e-9 or highs < 1 - 1e-9:
        raise TrueProfileError(f"receipt shares cannot add up to 100% inside their ranges "
                               f"(lowest {lows:.0%}, highest {highs:.0%})")
    shares = {k: min(max(drawn[k], r.low), r.high) for k, r in ranges.items()}
    gap = 1.0 - sum(shares.values())
    room = {k: (r.high - shares[k]) if gap > 0 else (shares[k] - r.low) for k, r in ranges.items()}
    total = sum(room.values())
    if total > 0 and gap:
        shares = {k: v + gap * room[k] / total for k, v in shares.items()}
    return {k: min(max(v, ranges[k].low), ranges[k].high) for k, v in shares.items()}


def _shares(d: _Drawer) -> dict[str, float]:
    ranges = {k: d.range(k) for k in RECEIPT_SHARE_KEYS}
    drawn = {k: d.world.draw(d.name(k), Uniform(r.low, r.high)) for k, r in ranges.items()}
    return bounded_shares(ranges, drawn)


def _business(d: _Drawer) -> dict[str, FactValue]:
    """Revenue, then each cost inside its range and inside what the budget leaves."""
    revenue_r = d.range("monthly_revenue")
    revenue = d.uniform("monthly_revenue", revenue_r.low, revenue_r.high)
    budget = COST_CAP * revenue
    rent_r, staff_r, suppliers_r = d.range("rent"), d.range("employees"), d.range("regular_suppliers")
    foreign_r = d.range("foreign_supplier_share")

    suppliers = d.count("regular_suppliers", suppliers_r.low, suppliers_r.high)
    supplier_floor = SUPPLIER_SPEND.low * revenue if suppliers else 0.0
    room = budget - rent_r.low - supplier_floor  # what payroll may take
    employees = d.count("employees", staff_r.low, min(staff_r.high, room / PAYROLL_PER_EMPLOYEE.low))
    per_head = d.uniform("payroll_per_employee", PAYROLL_PER_EMPLOYEE.low,
                         min(PAYROLL_PER_EMPLOYEE.high, room / employees if employees else PAYROLL_PER_EMPLOYEE.high))
    payroll = _cents(employees * per_head)
    rent = d.uniform("rent", rent_r.low, min(rent_r.high, budget - payroll - supplier_floor))
    spend = 0.0
    if suppliers:
        share = d.world.draw(d.name("supplier_spend"), Uniform(SUPPLIER_SPEND.low, SUPPLIER_SPEND.high))
        spend = _cents(max(min(share * revenue, budget - payroll - rent), supplier_floor))
    if payroll + rent + spend > budget + 0.01:
        raise TrueProfileError(_TOO_COSTLY)

    foreign_share = d.uniform("foreign_supplier_share", foreign_r.low, foreign_r.high, 4) if suppliers else 0.0
    foreign_suppliers = 0
    if foreign_share > 0:
        foreign_suppliers = min(suppliers, max(1, round(suppliers * foreign_share)))
        if foreign_share < 1 and foreign_suppliers == suppliers and suppliers > 1:
            foreign_suppliers = suppliers - 1
    return {
        "monthly_revenue": revenue,
        **_shares(d),
        "employees": employees,
        "monthly_payroll": payroll,
        "regular_suppliers": suppliers,
        "monthly_supplier_payments": spend,
        "foreign_supplier_share": foreign_share,
        "foreign_suppliers": foreign_suppliers,
        "rent": rent,
        "seasonality": d.choice("seasonality"),
        "opening_balance": _opening(d, payroll + rent + spend),
    }


_TOO_COSTLY = ("the template's lowest costs exceed what its lowest revenue (or income) can carry; "
               "the template should not have passed validation")


def _individual(d: _Drawer) -> dict[str, FactValue]:
    """Income, then each cost inside its range and inside what the budget leaves, keeping room
    for the lowest values of the costs still to draw."""
    income_r = d.range("monthly_income")
    income = d.uniform("monthly_income", income_r.low, income_r.high)
    budget = COST_CAP * income
    cash_r, card_r, atm_r = d.range("cash_income_share"), d.range("card_purchases_per_month"), \
        d.range("atm_withdrawals_per_month")
    housing_r, checks_r, wires_r = d.range("housing_payment"), d.range("check_deposits_per_month"), \
        d.range("foreign_wires_per_year")
    housing_low = housing_r.low
    atm_low = math.ceil(atm_r.low - 1e-9) * ATM_MEAN
    card_low = math.ceil(card_r.low - 1e-9) * CARD_PURCHASE_FLOOR

    per_wire = WIRE_OUT_SHARE * WIRE_AMOUNT.low * income / 12  # the least one wire a year costs a month
    free = budget - housing_low - atm_low - card_low
    wires = d.count("foreign_wires_per_year", wires_r.low, min(wires_r.high, free / per_wire if per_wire else 0))
    wire_amount, wire_cost = 0.0, 0.0
    if wires:
        most = free / (wires / 12 * WIRE_OUT_SHARE * income)
        fraction = d.world.draw(d.name("foreign_wire_amount"), Uniform(WIRE_AMOUNT.low, max(
            WIRE_AMOUNT.low, min(WIRE_AMOUNT.high, most))))
        wire_amount = _cents(income * fraction)
        wire_cost = wires / 12 * WIRE_OUT_SHARE * wire_amount
    atm = d.count("atm_withdrawals_per_month", atm_r.low,
                  min(atm_r.high, (budget - housing_low - card_low - wire_cost) / ATM_MEAN))
    atm_cost = atm * ATM_MEAN
    cards = d.count("card_purchases_per_month", card_r.low,
                    min(card_r.high, (budget - housing_low - atm_cost - wire_cost) / CARD_PURCHASE_FLOOR))
    card_floor = cards * CARD_PURCHASE_FLOOR
    housing = d.uniform("housing_payment", housing_r.low,
                        min(housing_r.high, budget - atm_cost - wire_cost - card_floor))
    card_spend = 0.0
    if cards:
        share = d.world.draw(d.name("monthly_card_spend"), Uniform(CARD_SPEND.low, CARD_SPEND.high))
        card_spend = _cents(max(min(share * income, budget - housing - atm_cost - wire_cost), card_floor))
    if housing + card_spend + atm_cost + wire_cost > budget + 0.01:
        raise TrueProfileError(_TOO_COSTLY)
    return {
        "monthly_income": income,
        "income_source": d.choice("income_source"),
        "cash_income_share": d.uniform("cash_income_share", cash_r.low, cash_r.high, 4),
        "card_purchases_per_month": cards,
        "monthly_card_spend": card_spend,
        "atm_withdrawals_per_month": atm,
        "housing_payment": housing,
        "check_deposits_per_month": d.count("check_deposits_per_month", checks_r.low, checks_r.high),
        "foreign_wires_per_year": wires,
        "foreign_wire_amount": wire_amount,
        "opening_balance": _opening(d, housing + card_spend + atm_cost + wire_cost),
    }


def _opening(d: _Drawer, monthly_costs: float) -> float:
    months = d.world.draw(d.name("opening_balance"), Uniform(OPENING_MONTHS.low, OPENING_MONTHS.high))
    return math.ceil(max(monthly_costs, 1.0) * months)
