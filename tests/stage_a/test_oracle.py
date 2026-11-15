"""The expected verdict comes from the approved card parameters, never from detectors."""

from __future__ import annotations

from pathlib import Path

import pytest

from redflag_sim.cards import load_card, set_param
from redflag_sim.stage_a.oracle import expected_verdict

REPO = Path(__file__).resolve().parents[2]

BASE = {
    "n_deposits": 4, "window_days": 4, "window_days_hours": 75.0, "deposit_amount": [8800, 9400],
    "n_accounts": 2, "n_branches": 2,
}


@pytest.fixture(scope="module")
def card():
    return load_card(REPO / "cards" / "rf_cash_structuring")


def _r(**changes):
    return {**BASE, **changes}


def test_default_positive_fires(card) -> None:
    verdict = expected_verdict(card, _r())

    assert verdict.expected == "fire"
    assert verdict.failing == ()


@pytest.mark.parametrize(
    ("changes", "expected", "failing"),
    [
        ({"n_deposits": 2}, "silent", ("c3.min_count",)),
        ({"n_deposits": 3}, "fire", ()),
        ({"deposit_amount": 10000}, "silent", ("c2.ctr_threshold",)),
        ({"deposit_amount": 9999.99}, "fire", ()),
        ({"deposit_amount": 7999.99}, "silent", ("c2.min_amount",)),
        ({"deposit_amount": 8000}, "fire", ()),
        ({"deposit_amount": [8500, 10000]}, "silent", ("c2.ctr_threshold",)),
        ({"n_branches": 4, "n_accounts": 1}, "fire", ()),
    ],
)
def test_threshold_predicates(card, changes, expected, failing) -> None:
    verdict = expected_verdict(card, _r(**changes))

    assert verdict.expected == expected
    assert verdict.failing == failing


def test_calendar_window_counts_days_not_hours(card) -> None:
    # Mon 17:00 -> Sat 08:00: 6 calendar days, but only 111 hours.
    verdict = expected_verdict(card, _r(n_deposits=3, window_days=6, window_days_hours=111.0))

    assert verdict.expected == "silent"
    assert verdict.failing == ("c4.max_days",)
    assert verdict.ambiguous == ("c4.max_days",)  # rolling hours would say fire; not confirmed


def test_confirmed_semantics_is_not_ambiguous(card) -> None:
    rolling = set_param(card, "c4.max_days", semantics="rolling_hours")

    verdict = expected_verdict(rolling, _r(n_deposits=3, window_days=6, window_days_hours=111.0))

    assert verdict.expected == "fire"
    assert verdict.ambiguous == ()


def test_missing_semantics_leaves_the_boundary_undefined(card) -> None:
    from dataclasses import replace

    c4 = card.condition("c4")
    loose = replace(c4, params={"max_days": replace(c4.params["max_days"], semantics=None)})
    card = replace(card, conditions=(*card.conditions[:3], loose))

    assert expected_verdict(card, _r(n_deposits=3, window_days=6, window_days_hours=111.0)).expected is None
    assert expected_verdict(card, _r(n_deposits=3, window_days=6, window_days_hours=130.0)).expected == "silent"
    assert expected_verdict(card, _r()).expected == "fire"


def test_wide_span_with_extra_deposits_is_not_judged(card) -> None:
    # 4 deposits over 6 days: 3 of them may still fit in 5 days, so the span alone cannot decide.
    verdict = expected_verdict(card, _r(n_deposits=4, window_days=6, window_days_hours=130.0))

    assert verdict.expected is None
    assert verdict.indeterminate


def test_missing_measurement_is_undefined(card) -> None:
    verdict = expected_verdict(card, _r(deposit_amount=None))

    assert verdict.expected is None
    assert not verdict.indeterminate


def _strict_count(card):
    from dataclasses import replace

    c3 = card.condition("c3")
    strict = replace(c3, params={"min_count": replace(c3.params["min_count"], comparison=">", value=2)})
    return replace(card, conditions=(*card.conditions[:2], strict, card.conditions[3]))


def test_strict_count_minimum_is_shared_by_sweep_and_oracle(card) -> None:
    from redflag_sim.stage_a.oracle import minimum_counts
    from redflag_sim.stage_a.sweep import plan_variants

    strict = _strict_count(card)
    [(dim, minimum)] = minimum_counts(strict, strict.dimension("window_days"))
    assert (dim.name, minimum) == ("n_deposits", 3)

    # A pinned span variant (3 deposits, 6 calendar days) is judged, not skipped.
    verdict = expected_verdict(strict, _r(n_deposits=3, window_days=6, window_days_hours=130.0))
    assert verdict.expected == "silent" and not verdict.indeterminate
    spans = [v for v in plan_variants(strict) if "window_days" in v.settings and "n_deposits" in v.settings]
    assert spans and {v.settings["n_deposits"] for v in spans if v.params == ("c4.max_days",)} == {3}


def test_code_parameters_do_not_break_the_plan(card) -> None:
    from dataclasses import replace

    from redflag_sim.cards.schema import Param
    from redflag_sim.stage_a.sweep import plan_variants

    c1 = replace(card.condition("c1"), params={"code": Param(value="CASH_DEPOSIT", comparison="==", unit="code",
                                                             why="cash")})
    dims = (*card.variation_dimensions,
            replace(card.dimension("n_branches"), name="deposit_code", range=None,
                    values=("CASH_DEPOSIT", "CHECK_DEPOSIT"), params=("c1.code",), measure={"stat": "codes"}))
    coded = replace(card, conditions=(c1, *card.conditions[1:]), variation_dimensions=dims)

    variants = plan_variants(coded)

    assert {v.settings["deposit_code"] for v in variants if "deposit_code" in v.settings} == {
        "CASH_DEPOSIT", "CHECK_DEPOSIT"}


def test_pairwise_includes_the_passing_side_of_strict_thresholds(card) -> None:
    from redflag_sim.stage_a.sweep import plan_variants

    pairs = [v for v in plan_variants(card) if v.purpose == "pairwise boundary" and "deposit_amount" in v.settings]

    assert pairs  # deposit_amount pairs probe c2.min_amount (>=): 8000 passes, 7999.99 fails
    assert {v.settings["deposit_amount"] for v in pairs} == {8000, 7999.99}


# ------------------------------------------------------------------ margins (R63, R64)
@pytest.mark.parametrize(
    ("ref", "margin", "changes", "expected"),
    [
        ("c2.min_amount", 200, {"deposit_amount": [7850, 9400]}, "either"),   # 150 below $8,000: inside
        ("c2.min_amount", 200, {"deposit_amount": [7799.99, 9400]}, "silent"),  # just outside the margin
        ("c2.min_amount", 200, {"deposit_amount": [8200.01, 9400]}, "fire"),
        ("c3.min_count", 1, {"n_deposits": 2}, "either"),
        ("c3.min_count", 1, {"n_deposits": 1}, "silent"),
        ("c4.max_days", 1, {"n_deposits": 3, "window_days": 6, "window_days_hours": 130.0}, "either"),
        ("c4.max_days", 1, {"n_deposits": 3, "window_days": 7, "window_days_hours": 150.0}, "silent"),
    ],
)
def test_inside_an_approximate_margin_either_result_is_acceptable(card, ref, margin, changes, expected) -> None:
    approx = set_param(card, ref, precision="approximate", margin=margin)

    verdict = expected_verdict(approx, _r(**changes))

    assert verdict.expected == expected
    assert (ref in verdict.within_margin) == (expected == "either")


def test_firm_thresholds_have_no_margin(card) -> None:
    assert expected_verdict(card, _r(deposit_amount=[7999.99, 9400])).expected == "silent"
    assert expected_verdict(card, _r(n_deposits=2)).expected == "silent"


def test_a_clear_failure_elsewhere_wins_over_a_margin(card) -> None:
    approx = set_param(card, "c3.min_count", precision="approximate", margin=1)

    verdict = expected_verdict(approx, _r(n_deposits=2, deposit_amount=[9400, 10000]))

    assert verdict.expected == "silent" and verdict.failing == ("c2.ctr_threshold",)
