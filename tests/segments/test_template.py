"""Segment templates: vocabulary, round trip, validation in plain words."""

from __future__ import annotations

from dataclasses import replace

import pytest

from redflag_sim.segments.template import (
    Range,
    SegmentTemplate,
    TemplateError,
    validate_template,
)
from redflag_sim.segments.vocabulary import (
    COUNTRIES,
    INDUSTRIES,
    OCCUPATIONS,
    PAYROLL_PER_EMPLOYEE,
    SETTINGS,
)
from redflag_sim.world.codes import CODES
from redflag_sim.world.institution import Profile

R = Range


def business(**overrides) -> SegmentTemplate:
    settings = {
        "monthly_revenue": R(40_000, 90_000),
        "cash_share_of_receipts": R(0.1, 0.3),
        "card_share_of_receipts": R(0.4, 0.6),
        "check_share_of_receipts": R(0.0, 0.1),
        "employees": R(2, 8),
        "regular_suppliers": R(3, 8),
        "foreign_supplier_share": R(0.0, 0.1),
        "foreign_countries": ("MX", "CA"),
        "rent": R(2_000, 4_000),
        "seasonality": ("none",),
        "years_trading": R(1, 15),
    }
    settings.update(overrides.pop("settings", {}))
    base = {
        "segment_id": "restaurant", "version": 1, "name": "Restaurants",
        "description": "Small restaurants", "customer_type": "business",
        "industries": ("Restaurants and Other Eating Places", "Drinking Places (Alcoholic Beverages)"),
        "settings": settings, "planned_kinds": frozenset(),
    }
    base.update(overrides)
    return SegmentTemplate(**base)


def individual(**overrides) -> SegmentTemplate:
    settings = {
        "monthly_income": R(3_000, 6_000),
        "income_source": ("salary",),
        "cash_income_share": R(0.0, 0.05),
        "card_purchases_per_month": R(10, 40),
        "atm_withdrawals_per_month": R(1, 5),
        "housing_payment": R(900, 1_800),
        "check_deposits_per_month": R(0, 1),
    }
    settings.update(overrides.pop("settings", {}))
    base = {
        "segment_id": "salaried", "version": 1, "name": "Salaried",
        "description": "Salaried workers", "customer_type": "individual",
        "industries": ("nurse", "teacher"), "settings": settings, "planned_kinds": frozenset(),
    }
    base.update(overrides)
    return SegmentTemplate(**base)


def problems(t: SegmentTemplate, institution: Profile | None = None) -> list[str]:
    return validate_template(t, institution or Profile.default())


def test_vocabulary_is_fixed_and_neutral():
    assert 25 <= len(OCCUPATIONS) <= 40 and "nurse" in OCCUPATIONS
    assert "US" in COUNTRIES and "ZZ" not in COUNTRIES
    for setting in SETTINGS.values():
        assert setting.kinds <= set(CODES) | {"FOREIGN"}
        assert setting.customer_types <= {"individual", "business"}
    assert PAYROLL_PER_EMPLOYEE == R(2_800, 4_200)


def test_industries_are_the_naics_2022_industry_groups():
    from redflag_sim.segments.naics import NAICS_INDUSTRY_GROUPS

    assert len(NAICS_INDUSTRY_GROUPS) == 298
    assert all(len(code) == 4 and code.isdigit() for code in NAICS_INDUSTRY_GROUPS)
    assert INDUSTRIES == tuple(NAICS_INDUSTRY_GROUPS.values())
    assert len(set(INDUSTRIES)) == len(INDUSTRIES)
    assert NAICS_INDUSTRY_GROUPS["1111"] == "Oilseed and Grain Farming"
    assert NAICS_INDUSTRY_GROUPS["1121"] == "Cattle Ranching and Farming"
    assert NAICS_INDUSTRY_GROUPS["7225"] == "Restaurants and Other Eating Places"
    assert NAICS_INDUSTRY_GROUPS["7132"] == "Gambling Industries"
    # government, the postal service and private households are not business customers
    assert not [c for c in NAICS_INDUSTRY_GROUPS if c.startswith("92") or c in ("4911", "8141")]
    assert "restaurant" not in INDUSTRIES  # the old hand-written words are gone


def test_a_farm_segment_is_expressible():
    farm = business(industries=("Oilseed and Grain Farming", "Cattle Ranching and Farming"),
                    settings={**business().settings, "seasonality": ("summer_peak",)})
    assert problems(farm) == []


def test_the_builtin_shapes_are_valid():
    assert problems(business()) == []
    assert problems(individual()) == []


def test_round_trip_and_hash_ignore_version():
    t = business()
    assert SegmentTemplate.from_dict(t.to_dict()) == t
    assert t.sha256() == replace(t, version=9).sha256()
    assert t.sha256() != replace(t, name="Other").sha256()
    assert hash(t) == hash(SegmentTemplate.from_dict(t.to_dict()))


def test_settings_are_read_only():
    with pytest.raises(TypeError):
        business().settings["rent"] = R(1, 2)  # type: ignore[index]


def test_unknown_setting_is_refused():
    with pytest.raises(TemplateError, match="crypto_share"):
        business(settings={"crypto_share": R(0, 0.1)})
    data = business().to_dict()
    data["settings"]["crypto_share"] = {"low": 0, "high": 0.1}
    with pytest.raises(TemplateError, match="crypto_share"):
        SegmentTemplate.from_dict(data)


def test_industries_outside_the_vocabulary_are_refused():
    with pytest.raises(TemplateError, match="structuring front"):
        business(industries=("structuring front",))
    with pytest.raises(TemplateError, match="nurse"):  # an occupation on a business segment
        business(industries=("nurse",))
    with pytest.raises(TemplateError):
        individual(industries=("Restaurants and Other Eating Places",))
    with pytest.raises(TemplateError, match="restaurant"):  # the pre-NAICS words are refused
        business(industries=("restaurant",))


def test_unknown_planned_kind_is_refused():
    with pytest.raises(TemplateError, match="STRUCTURING"):
        business(planned_kinds=frozenset({"STRUCTURING"}))


def test_a_business_setting_on_an_individual_segment_is_refused():
    with pytest.raises(TemplateError, match="rent"):
        individual(settings={"rent": R(1_000, 2_000)})


def test_a_range_setting_needs_a_range_and_a_choice_needs_values():
    with pytest.raises(TemplateError, match="monthly_income"):
        individual(settings={"monthly_income": ("salary",)})
    with pytest.raises(TemplateError, match="income_source"):
        individual(settings={"income_source": R(1, 2)})


def test_bad_customer_type_is_refused():
    with pytest.raises(TemplateError, match="customer_type"):
        business(customer_type="trust")


@pytest.mark.parametrize(
    ("key", "value", "label"),
    [
        ("employees", R(5, 1), SETTINGS["employees"].label),
        ("cash_share_of_receipts", R(-0.1, 0.2), SETTINGS["cash_share_of_receipts"].label),
        ("foreign_supplier_share", R(0.0, 1.4), SETTINGS["foreign_supplier_share"].label),
        ("rent", R(-5, 100), SETTINGS["rent"].label),
    ],
)
def test_low_above_high_negative_and_overfull_shares_are_problems(key, value, label):
    found = problems(business(settings={key: value}))
    assert len(found) == 1 and label in found[0]
    assert "_" not in found[0]  # plain words, not setting keys


def test_receipt_shares_with_lows_past_one_are_one_problem():
    t = business(settings={"cash_share_of_receipts": R(0.5, 0.6), "card_share_of_receipts": R(0.4, 0.6),
                           "check_share_of_receipts": R(0.2, 0.3)})
    found = problems(t)
    assert len(found) == 1
    for key in ("cash_share_of_receipts", "card_share_of_receipts", "check_share_of_receipts"):
        assert SETTINGS[key].label in found[0]


def test_receipt_shares_that_cannot_reach_one_are_one_problem():
    t = business(settings={"cash_share_of_receipts": R(0.1, 0.2), "card_share_of_receipts": R(0.4, 0.6),
                           "check_share_of_receipts": R(0.0, 0.1)})
    found = problems(t)
    assert len(found) == 1 and "less than 100%" in found[0]
    assert SETTINGS["card_share_of_receipts"].label in found[0]
    missing = business()
    missing = replace(missing, settings={k: v for k, v in missing.settings.items()
                                         if k not in ("card_share_of_receipts", "check_share_of_receipts")})
    assert any("less than 100%" in p for p in problems(missing))
    exact = business(settings={"cash_share_of_receipts": R(0.2, 0.2), "card_share_of_receipts": R(0.7, 0.7),
                               "check_share_of_receipts": R(0.1, 0.1)})
    assert problems(exact) == []


def test_lowest_costs_must_fit_under_the_cost_cap():
    # rent 5,000 + 2 x 2,800 payroll + suppliers at 15% of 15,000 = 12,850 > 85% of 15,000 (12,750)
    t = business(settings={"monthly_revenue": R(15_000, 40_000), "employees": R(2, 4), "rent": R(5_000, 6_000)})
    found = problems(t)
    assert len(found) == 1 and "costs can exceed revenue" in found[0].lower()
    assert SETTINGS["rent"].label in found[0] and "85%" in found[0]
    no_suppliers = business(settings={"monthly_revenue": R(15_000, 40_000), "employees": R(2, 4),
                                      "rent": R(5_000, 6_000), "regular_suppliers": R(0, 0),
                                      "foreign_supplier_share": R(0, 0)})
    assert problems(no_suppliers) == []  # 10,600 fits under 12,750 without suppliers
    person = individual(settings={"monthly_income": R(2_000, 3_000), "housing_payment": R(1_700, 1_900)})
    found = problems(person)
    assert len(found) == 1 and "costs can exceed revenue" in found[0].lower()
    assert SETTINGS["housing_payment"].label in found[0]


def test_foreign_activity_needs_suppliers_and_countries():
    no_suppliers = business(settings={"regular_suppliers": R(0, 4), "foreign_supplier_share": R(0, 0.2)})
    found = problems(no_suppliers)
    assert len(found) == 1 and "at least one regular supplier" in found[0]
    no_countries = business()
    no_countries = replace(no_countries, settings={k: v for k, v in no_countries.settings.items()
                                                   if k != "foreign_countries"})
    found = problems(no_countries)
    assert len(found) == 1 and "name at least one country" in found[0]
    assert problems(replace(no_countries, settings={**no_countries.settings,
                                                    "foreign_supplier_share": R(0, 0)})) == []
    wires = individual(settings={"foreign_wires_per_year": R(0, 4)})
    found = problems(wires)
    assert len(found) == 1 and "name at least one country" in found[0]
    assert SETTINGS["foreign_wires_per_year"].label in found[0]
    assert problems(individual(settings={"foreign_wires_per_year": R(0, 4), "foreign_countries": ("MX",)})) == []


def test_unknown_country_is_a_problem():
    found = problems(business(settings={"foreign_countries": ("ZZ",)}))
    assert len(found) == 1 and "ZZ" in found[0] and SETTINGS["foreign_countries"].label in found[0]


def test_unknown_choice_is_a_problem():
    found = problems(business(settings={"seasonality": ("monsoon",)}))
    assert len(found) == 1 and "monsoon" in found[0]


def test_costs_above_revenue_is_a_problem():
    t = business(settings={"monthly_revenue": R(10_000, 12_000), "employees": R(4, 8), "rent": R(3_000, 4_000)})
    found = problems(t)
    assert len(found) == 1 and "costs can exceed revenue" in found[0].lower()
    ok = business(settings={"monthly_revenue": R(10_000, 12_000), "employees": R(1, 8), "rent": R(1_000, 4_000)})
    assert problems(ok) == []


def test_a_kind_the_institution_does_not_offer_is_a_problem():
    no_wires = Profile.from_dict({"offered": [c for c in CODES if c != "WIRE_OUT"]})
    found = problems(business(settings={"foreign_supplier_share": R(0.05, 0.1)}), no_wires)
    assert len(found) == 1
    assert SETTINGS["foreign_supplier_share"].label in found[0] and "Outgoing wire" in found[0]
    # switched to zero, the wires are never needed
    assert problems(business(settings={"foreign_supplier_share": R(0, 0)}), no_wires) == []


def test_cash_above_what_the_deposit_limit_allows_is_a_problem():
    capped = Profile.from_dict({"limits": {"CASH_DEPOSIT": {"business": {"daily": 500}}}})
    t = business(settings={"monthly_revenue": R(80_000, 90_000), "cash_share_of_receipts": R(0.5, 0.6),
                           "card_share_of_receipts": R(0.1, 0.3), "check_share_of_receipts": R(0, 0.1)})
    found = problems(t, capped)
    assert len(found) == 1 and SETTINGS["cash_share_of_receipts"].label in found[0]
    assert "deposit limit" in found[0]
    assert problems(t) == []  # no limit, no problem
    modest = business(settings={"monthly_revenue": R(8_000, 10_000), "employees": R(1, 2), "rent": R(1_000, 2_000)})
    assert problems(modest, capped) == []


def test_planned_kinds_must_be_generated():
    t = business(planned_kinds=frozenset({"FOREIGN"}), settings={"foreign_supplier_share": R(0, 0)})
    found = problems(t)
    assert len(found) == 1 and "planned foreign activity never happens" in found[0].lower()
    assert problems(business(planned_kinds=frozenset({"FOREIGN", "CASH_DEPOSIT"}))) == []
    t2 = business(planned_kinds=frozenset({"CASH_DEPOSIT"}), settings={"cash_share_of_receipts": R(0, 0)})
    assert any("cash deposit" in p.lower() and "never happens" in p for p in problems(t2))


def test_kinds_follow_the_settings():
    t = business(settings={"foreign_supplier_share": R(0, 0), "cash_share_of_receipts": R(0, 0)})
    assert "CASH_DEPOSIT" not in t.kinds() and "FOREIGN" not in t.kinds() and "WIRE_OUT" not in t.kinds()
    t = business(settings={"foreign_supplier_share": R(0, 0.1), "cash_share_of_receipts": R(0.1, 0.2)})
    assert {"CASH_DEPOSIT", "WIRE_OUT", "FOREIGN"} <= t.kinds()
    assert {"CARD_PURCHASE", "PAYROLL"}.isdisjoint(t.kinds())
    assert {"CARD_PURCHASE", "ATM_WITHDRAWAL", "BILL_PAY", "PAYROLL"} <= individual().kinds()
    assert "FOREIGN" not in individual().kinds()
    with_wires = individual(settings={"foreign_wires_per_year": R(1, 4), "foreign_countries": ("MX",)})
    assert {"WIRE_IN", "WIRE_OUT", "FOREIGN"} <= with_wires.kinds()


def test_income_and_revenue_claim_only_the_activity_they_generate():
    assert "ACH_CREDIT" not in individual().kinds()
    assert "ACH_CREDIT" not in SETTINGS["monthly_income"].kinds
    card_off = business(settings={"card_share_of_receipts": R(0, 0)})
    assert "ACH_CREDIT" not in card_off.kinds()
    assert "ACH_CREDIT" in business().kinds()
    found = problems(business(planned_kinds=frozenset({"ACH_CREDIT"}),
                              settings={"card_share_of_receipts": R(0, 0)}))
    assert any("never happens" in p for p in found)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_numbers_are_refused(bad):
    found = problems(business(settings={"rent": R(bad, 4_000)}))
    assert len(found) == 1 and SETTINGS["rent"].label in found[0]
    data = business().to_dict()
    data["settings"]["rent"] = {"low": 1_000, "high": bad}
    with pytest.raises(TemplateError, match="rent"):
        SegmentTemplate.from_dict(data)


# ------------------------------------------------------------------ institution limits at the high end
def _capped(code: str, ctype: str, **limit) -> Profile:
    return Profile.from_dict({"limits": {code: {ctype: limit}}})


def test_cash_is_checked_against_the_daily_cap_at_the_high_end():
    # Lows fit (5% of $20,000 = $1,000 a month); highs need far more deposits than a month has days.
    t = business(settings={"monthly_revenue": R(20_000, 150_000), "cash_share_of_receipts": R(0.05, 0.5),
                           "card_share_of_receipts": R(0.4, 0.9), "check_share_of_receipts": R(0, 0.1),
                           "employees": R(1, 3), "rent": R(1_000, 2_000)})
    capped = _capped("CASH_DEPOSIT", "business", daily=500)
    found = problems(t, capped)
    assert len(found) == 1 and SETTINGS["cash_share_of_receipts"].label in found[0]
    assert "deposit limit" in found[0] and "$500" in found[0]


def test_a_cap_the_deposit_split_can_honour_is_not_a_problem():
    # $27,000 of cash a month at the high end: split into deposits of about $2,100 under a $3,000 cap.
    t = business(settings={"monthly_revenue": R(40_000, 90_000), "cash_share_of_receipts": R(0.1, 0.3)})
    assert problems(t, _capped("CASH_DEPOSIT", "business", per_transaction=3_000)) == []
    assert problems(t, _capped("CHECK_DEPOSIT", "business", daily=1_000)) == []


@pytest.mark.parametrize(("code", "ctype", "limit", "label"), [
    ("PAYROLL", "individual", {"per_transaction": 1_000}, "Monthly income"),
    ("PAYROLL", "individual", {"daily": 2_000}, "Monthly income"),
    ("BILL_PAY", "individual", {"per_transaction": 1_000}, "Monthly housing payment"),
    ("BILL_PAY", "business", {"daily": 3_000}, "Monthly rent"),
    ("ACH_DEBIT", "business", {"per_transaction": 5_000}, "Number of employees"),
    ("ACH_DEBIT", "business", {"per_transaction": 5_000}, "Regular suppliers"),
    ("WIRE_OUT", "business", {"per_transaction": 500}, "Share of supplier payments sent abroad"),
    ("CARD_PURCHASE", "individual", {"daily": 100}, "Card purchases per month"),
    ("ATM_WITHDRAWAL", "individual", {"per_transaction": 50}, "ATM withdrawals per month"),
])
def test_a_cap_below_the_postings_a_setting_makes_is_a_problem(code, ctype, limit, label):
    t = business(settings={"foreign_supplier_share": R(0, 0.5)}) if ctype == "business" else individual()
    found = problems(t, _capped(code, ctype, **limit))
    assert any(p.startswith(label) and "limit" in p for p in found), found


def test_a_cap_above_the_postings_is_not_a_problem():
    for code, ctype, cap in (("PAYROLL", "individual", 5_000), ("BILL_PAY", "individual", 2_000),
                             ("ACH_DEBIT", "business", 100_000), ("ATM_WITHDRAWAL", "individual", 1_000)):
        t = business() if ctype == "business" else individual()
        assert problems(t, _capped(code, ctype, per_transaction=cap, daily=cap)) == [], code


def test_a_payroll_cap_that_would_drop_every_paycheck_is_a_problem():
    found = problems(individual(), _capped("PAYROLL", "individual", per_transaction=1_000))
    assert len(found) == 1 and "Payroll deposit" in found[0] and "$1,000" in found[0]


@pytest.mark.parametrize("key", ["employees", "regular_suppliers", "atm_withdrawals_per_month",
                                 "card_purchases_per_month", "check_deposits_per_month",
                                 "foreign_wires_per_year"])
def test_a_count_range_without_a_whole_number_is_a_problem(key):
    make = business if key in ("employees", "regular_suppliers") else individual
    extra = {"foreign_countries": ("MX",)} if key == "foreign_wires_per_year" else {}
    found = problems(make(settings={key: R(0.2, 0.8), **extra}))
    assert any(p.startswith(SETTINGS[key].label) and "whole number" in p for p in found), found
    assert not any("whole number" in p for p in problems(make(settings={key: R(0.5, 1.5), **extra})))


# ------------------------------------------------------------------ fit predicates (Codex I7)
def _card(code: str, direction: str, country: str | None = None):
    import dataclasses
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from stage_b.conftest import _simple_card

    card = _simple_card(f"rf_{code.lower()}", code, direction)
    if country:  # every dimension measures postings to or from this country
        dims = tuple(dataclasses.replace(d, measure={**d.measure, "counterparty_country": country})
                     for d in card.variation_dimensions)
        card = dataclasses.replace(card, variation_dimensions=dims)
    return card


def test_a_count_whose_only_whole_draw_is_zero_generates_no_activity():
    from redflag_sim.segments import fit

    t = individual(settings={"check_deposits_per_month": R(0, 0.5)})
    assert problems(t) == []  # zero check deposits is a valid choice ...
    assert "CHECK_DEPOSIT" not in t.kinds()  # ... but it is no check-deposit activity
    assert fit.fits(_card("CHECK_DEPOSIT", "credit"), t)
    assert "CHECK_DEPOSIT" in individual(settings={"check_deposits_per_month": R(0, 1)}).kinds()


def test_a_us_only_country_list_is_not_foreign_activity():
    t = individual(settings={"foreign_wires_per_year": R(1, 4), "foreign_countries": ("US",)})
    assert any(SETTINGS["foreign_countries"].label in p and "US" in p for p in problems(t)), problems(t)
    assert "FOREIGN" not in t.kinds() and t.foreign_codes() == frozenset()
    mixed = individual(settings={"foreign_wires_per_year": R(1, 4), "foreign_countries": ("US", "MX")})
    assert any("US" in p for p in problems(mixed))
    assert "FOREIGN" in mixed.kinds()  # MX is abroad


def test_foreign_activity_in_one_direction_does_not_meet_a_condition_in_the_other():
    """Outgoing foreign supplier wires don't make a segment fit a card on incoming foreign wires."""
    from redflag_sim.segments import fit

    importer = business(settings={"foreign_supplier_share": R(0.2, 0.4), "foreign_countries": ("MX",)})
    assert importer.foreign_codes() == {"WIRE_OUT"}
    incoming = _card("WIRE_IN", "credit", "MX")
    outgoing = _card("WIRE_OUT", "debit", "MX")
    assert fit.fits(outgoing, importer) == []
    assert fit.fits(incoming, importer), "outgoing foreign wires met an incoming foreign-wire condition"
    assert fit.supported(incoming, importer, "c1") == frozenset()
    senders = individual(settings={"foreign_wires_per_year": R(2, 6), "foreign_countries": ("MX",)})
    assert fit.fits(incoming, senders) == [] and fit.fits(outgoing, senders) == []
    # Widening offers what would make the condition met, and nothing when no setting can.
    assert fit.missing_kinds(incoming, importer, Profile.default()) == ()
    assert set(fit.missing_kinds(incoming, individual(), Profile.default())) == {"WIRE_IN", "FOREIGN"}
