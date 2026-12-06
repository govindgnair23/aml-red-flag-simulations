"""From a true profile to world-core rules and declared customer fields (R91, R93a).

Stable facts come from the profile only; each rule draws just its month-to-month variation
through its ``RuleContext``. Rules keep the default rules' names where they play the same
part, so an intervention's ``replace=`` works on profiled customers as on default ones.
The codes posted per setting follow ``vocabulary.SETTINGS[...].kinds``.
"""

from __future__ import annotations

import math
from typing import Any

from redflag_sim.segments.truth import TrueProfile
from redflag_sim.segments.vocabulary import ATM_MEAN, BUSINESS, WIRE_OUT_SHARE
from redflag_sim.world.draws import Fixed, IntRange, LogNormal
from redflag_sim.world.rules import (
    AtmWithdrawal,
    CardSpend,
    ForeignWires,
    Payments,
    Receipts,
    Rent,
    Rule,
    Salary,
    StaffPayroll,
    SupplierPayments,
)

__all__ = ["ATM_MEAN", "GENERATION_RULES_VERSION", "WIRE_OUT_SHARE", "declared_fields", "rules_for"]

#: Bump when ``rules_for`` or the rules it uses generate different rows from the same profile.
#: 2: card purchases and personal check deposits are held under the institution's caps.
GENERATION_RULES_VERSION = 2

#: Declared expected monthly volume is rounded down to a multiple of this (R93a).
VOLUME_BAND = {BUSINESS: 5_000, "individual": 1_000}
#: Log-scale spread of card purchase amounts.
CARD_SIGMA = 0.6
#: A personal check deposit's median amount.
CHECK_MEDIAN = 150.0


def rules_for(profile: TrueProfile) -> tuple[Rule, ...]:
    """The everyday-activity rules that realise ``profile``."""
    return _business(profile) if profile.customer_type == BUSINESS else _individual(profile)


def _business(p: TrueProfile) -> tuple[Rule, ...]:
    f = p.facts
    revenue, season = float(f["monthly_revenue"]), str(f.get("seasonality", "none"))
    suppliers, foreign = int(f["regular_suppliers"]), int(f["foreign_suppliers"])
    spend, foreign_share = float(f["monthly_supplier_payments"]), float(f["foreign_supplier_share"])
    domestic = suppliers - foreign
    if domestic == 0 and foreign_share < 1 and suppliers:
        domestic = 1  # a single supplier paid both ways: it is supplier 0 in both rules
    rules: list[Rule] = [
        Receipts("card_settlements", "ACH_CREDIT", revenue * float(f["card_share_of_receipts"]),
                 typical=5_000, seasonality=season, min_count=4),
        Receipts("cash_deposits", "CASH_DEPOSIT", revenue * float(f["cash_share_of_receipts"]),
                 typical=2_500, seasonality=season, min_count=2),
        Receipts("check_deposits", "CHECK_DEPOSIT", revenue * float(f["check_share_of_receipts"]),
                 typical=1_500, seasonality=season),
        StaffPayroll(float(f["monthly_payroll"])),
        SupplierPayments(domestic, spend * (1 - foreign_share), "ACH_DEBIT", ("US",), first=0),
        SupplierPayments(foreign, spend * foreign_share, "WIRE_OUT", tuple(f["foreign_countries"]),
                         first=suppliers - foreign, name="supplier_wires"),
    ]
    rules.append(Rent(amount=Fixed(float(f["rent"]))))  # posts nothing at zero; the name stays replaceable
    return tuple(rules)


def _individual(p: TrueProfile) -> tuple[Rule, ...]:
    f = p.facts
    income, cash_share = float(f["monthly_income"]), float(f["cash_income_share"])
    cards, card_spend = int(f["card_purchases_per_month"]), float(f["monthly_card_spend"])
    atm = int(f["atm_withdrawals_per_month"])
    average = card_spend / cards if cards else 1.0
    # Every rule is present whatever the facts (a zero posts nothing), so each name stays replaceable.
    rules: list[Rule] = [
        Salary(amount=Fixed(round(income * (1 - cash_share) / 2, 2))),
        Rent(amount=Fixed(float(f["housing_payment"]))),
        CardSpend(count=_around(cards), amount=LogNormal(median=max(average, 1.0) / math.exp(CARD_SIGMA**2 / 2),
                                                          sigma=CARD_SIGMA), capped=True),
        Receipts("cash_deposits", "CASH_DEPOSIT", income * cash_share, typical=600),
        AtmWithdrawal(count=_around(atm)),
        Payments(name="check_deposits", code="CHECK_DEPOSIT", count=int(f["check_deposits_per_month"]),
                 amount=LogNormal(median=CHECK_MEDIAN, sigma=0.6), capped=True),
        ForeignWires(per_year=float(f["foreign_wires_per_year"]), amount=float(f["foreign_wire_amount"]),
                     countries=tuple(f["foreign_countries"]), out_share=WIRE_OUT_SHARE),
    ]
    return tuple(rules)


def _around(n: int) -> IntRange:
    """A monthly count near ``n`` (within about 15%), averaging ``n``."""
    return IntRange(round(0.85 * n), round(1.15 * n))


def declared_fields(profile: TrueProfile) -> dict[str, Any]:
    """What the customer would plausibly declare at onboarding: never the exact truth (R93a)."""
    key = "monthly_revenue" if profile.customer_type == BUSINESS else "monthly_income"
    band = VOLUME_BAND[profile.customer_type]
    return {
        "occupation": profile.industry,
        "expected_monthly_volume": math.floor(float(profile.facts[key]) / band) * band,
    }
