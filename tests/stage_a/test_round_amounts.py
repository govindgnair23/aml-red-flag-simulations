"""Round-amount rules (multiple_of): the oracle must apply them to every amount a variant changes.

Reproduces a live failure: a card with "at least $10,000" and "a multiple of $100" expected a
$10,000.01 wire to be flagged (the roundness rule was not evaluated), so a correct detector was
blamed three times.
"""

from __future__ import annotations

import copy

import pytest

from redflag_sim.cards import CardError
from redflag_sim.cards.render import render_text
from redflag_sim.cards.schema import Card
from redflag_sim.stage_a.oracle import expected_verdict
from redflag_sim.stage_a.sweep import plan_variants

ROUND_WIRES = {
    "id": "rf_round_wires", "version": 1, "status": "draft",
    "source": {"document": "Doc", "citation": "", "text": "Many large round-dollar funds transfers."},
    "conditions": [
        {"id": "c1", "text": "Outgoing wires.", "template": "Outgoing wires."},
        {"id": "c2", "text": "Large.", "template": "Each wire is at least {min_amount}.",
         "params": {"min_amount": {"value": 10000, "comparison": ">=", "unit": "usd", "why": "large"}}},
        {"id": "c3", "text": "Round.", "template": "Each wire amount is a multiple of {rounding_unit}.",
         "params": {"rounding_unit": {"value": 100, "comparison": "multiple_of", "unit": "usd", "why": "round"}}},
        {"id": "c4", "text": "Many.", "template": "At least {min_count} such wires within {window_days} calendar days.",
         "params": {"min_count": {"value": 5, "comparison": ">=", "unit": "count", "why": "many"},
                    "window_days": {"value": 30, "comparison": "<=", "unit": "days", "semantics": "calendar_days",
                                    "why": "a month"}},
         "depends_on": ["c1", "c2", "c3"]},
    ],
    "required_fields": ["transactions.code", "transactions.amount", "transactions.ts"],
    "variation_dimensions": [
        {"name": "wire_count", "range": [5, 10], "param": "c4.min_count", "measure": {"stat": "count", "code": "WIRE_OUT"}},
        {"name": "wire_amount", "range": [10000, 50000], "param": "c2.min_amount",
         "measure": {"stat": "amount", "code": "WIRE_OUT"}},
        {"name": "wire_span", "range": [1, 30], "param": "c4.window_days",
         "measure": {"stat": "span_days", "code": "WIRE_OUT"}},
    ],
}
BASE = {"wire_count": 5, "wire_span": 20, "wire_span_hours": 400.0}


@pytest.fixture
def card() -> Card:
    return Card.from_dict(copy.deepcopy(ROUND_WIRES))


def _amounts(*values):
    lo, hi = min(values), max(values)
    return {"wire_amount": lo if lo == hi else [lo, hi], "wire_amount_values": sorted(set(values))}


@pytest.mark.parametrize(
    ("amounts", "expected", "failing"),
    [
        ((10000.01,), "silent", ("c3.rounding_unit",)),   # the live case: large, but not round
        ((10100,), "fire", ()),
        ((9900,), "silent", ("c2.min_amount",)),          # round, but not large
        ((10000, 12300, 45000), "fire", ()),
        ((10000, 12350), "silent", ("c3.rounding_unit",)),
    ],
)
def test_unlinked_round_rule_applies_to_varied_amounts(card, amounts, expected, failing) -> None:
    verdict = expected_verdict(card, {**BASE, **_amounts(*amounts)})

    assert verdict.expected == expected
    assert verdict.failing == failing


def test_without_individual_amounts_the_round_rule_is_undefined(card) -> None:
    verdict = expected_verdict(card, {**BASE, "wire_amount": [10000, 12300]})

    assert verdict.expected is None


def test_sweep_steps_on_the_round_grid(card) -> None:
    amounts = {v.settings["wire_amount"] for v in plan_variants(card) if v.settings.keys() == {"wire_amount"}}

    assert {9999.99, 10000, 10000.01, 9900, 10100} <= amounts


@pytest.mark.parametrize("bad", [{"value": 0}, {"value": -5}, {"unit": "days"}])
def test_multiple_of_needs_a_positive_amount_or_count(bad) -> None:
    data = copy.deepcopy(ROUND_WIRES)
    data["conditions"][2]["params"]["rounding_unit"].update(bad)

    with pytest.raises(CardError, match="multiple_of"):
        Card.from_dict(data)


def test_sentence_does_not_repeat_the_unit(card) -> None:
    text = render_text(card)

    assert "within 30 calendar days." in text
    assert "calendar days calendar days" not in text
    assert "a multiple of $100" in text


def _misdrafted() -> Card:
    """The live card's mistake: "a multiple of $100" written as "exactly $100"."""
    data = copy.deepcopy(ROUND_WIRES)
    data["conditions"][2]["params"]["rounding_unit"]["comparison"] = "=="
    return Card.from_dict(data)


def test_misdrafted_round_rule_is_warned_about(card) -> None:
    from redflag_sim.cards import rule_warnings

    [(ref, warning)] = rule_warnings(_misdrafted())

    assert ref == "c3.rounding_unit" and "a multiple of" in warning
    assert rule_warnings(card) == []


def test_changing_the_rule_type_fixes_it_and_bumps_the_version() -> None:
    from redflag_sim.cards import rule_warnings, set_param

    wrong = _misdrafted()

    fixed = set_param(wrong, "c3.rounding_unit", comparison="multiple_of")

    assert fixed.param("c3.rounding_unit").comparison == "multiple_of"
    assert fixed.version == wrong.version + 1 and rule_warnings(fixed) == []
    assert expected_verdict(fixed, {**BASE, **_amounts(8000.01)}).expected == "silent"
    with pytest.raises(CardError, match="comparison"):
        set_param(wrong, "c3.rounding_unit", comparison="about")
