"""Regression: the funnel card's c4 ("debits add up to at least 80%") from the first live approval.

- The committed detector summed every debit (rent, card spend), so it over-cited and fired
  at 79% while the oracle said "not flagged".
- With the confirmed scope (wires, cash withdrawals, ATM, person-to-person), the scoped
  detector cites only the outflows, and the over-citation feedback names what the scope
  leaves out.
- With "about 80%, give or take 5 points", a 79% variant is not a detector mistake.
- A firm threshold keeps its exact boundary: a planted ``>`` instead of ``>=`` is caught.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from redflag_sim.cards import load_card, set_param
from redflag_sim.detect import run_detector
from redflag_sim.stage_a.authors import detector_author_message
from redflag_sim.stage_a.checks import overcitation_check
from redflag_sim.stage_a.examples import run_example
from redflag_sim.stage_a.oracle import margin_hits
from redflag_sim.stage_a.sweep import Variant, build_variants, judge, plan_variants

REPO = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).with_name("fixtures")
POSITIVE = FIXTURES / "funnel_positive.py"
ALL_DEBITS = FIXTURES / "funnel_all_debits.sql"
SCOPED = FIXTURES / "funnel_outflows.sql"
GT_DEPOSITS = FIXTURES / "funnel_gt_deposits.sql"


@pytest.fixture(scope="module")
def card():
    """The repo card: c4 scoped to outflows, 80% approximate (±5 points), everything else firm."""
    return load_card(REPO / "cards" / "rf_funnel_account")


@pytest.fixture(scope="module")
def firm_card(card):
    return set_param(card, "c4.min_outflow_ratio", precision="firm")


@pytest.fixture(scope="module")
def positive(tmp_path_factory):
    run = run_example(POSITIVE, tmp_path_factory.mktemp("funnel") / "positive")
    assert run.ok, run.error
    return run


@pytest.fixture(scope="module")
def variants(card, tmp_path_factory):
    wanted = [
        Variant("outflow_ratio=0.79", {"outflow_ratio": 0.79}, ("c4.min_outflow_ratio",)),
        Variant("n_deposits=4", {"n_deposits": 4}, ("c3.min_deposits",)),
    ]
    runs = build_variants(card, POSITIVE, tmp_path_factory.mktemp("funnel_variants"), variants=wanted)
    assert all(r.run.ok and not r.mismatches for r in runs), [(r.run.error, r.mismatches) for r in runs]
    return runs


def _cases(card, positive, detector):
    return [("the positive example", positive, run_detector(
        detector, positive.observable_dir, flag_id=card.id, evidence_txn_ids=list(positive.evidence_txn_ids)))]


def test_the_detector_author_is_told_the_scope_and_the_margin(card) -> None:
    message = detector_author_message(card)

    assert "codes:\n    - WIRE_OUT\n    - CASH_WITHDRAWAL\n    - ATM_WITHDRAWAL\n    - P2P_OUT" in message
    assert "precision: approximate" in message and "margin: 0.05" in message


def test_the_unscoped_detector_over_cites_and_is_told_what_the_scope_leaves_out(card, positive) -> None:
    result = overcitation_check(card, _cases(card, positive, ALL_DEBITS))

    assert not result.passed
    [feedback] = result.feedback
    assert "card purchases" in feedback and "bills and rent paid online" in feedback
    assert "c4 counts only WIRE_OUT, CASH_WITHDRAWAL, ATM_WITHDRAWAL, P2P_OUT" in feedback


def test_with_the_scope_the_over_citation_disappears(card, positive) -> None:
    result = overcitation_check(card, _cases(card, positive, SCOPED))

    assert result.passed, result.feedback


def test_the_measured_ratio_counts_only_scoped_debits(variants) -> None:
    ratio = next(r for r in variants if r.variant.name == "outflow_ratio=0.79")

    assert ratio.realized["outflow_ratio"] == pytest.approx(0.79, abs=0.005)


def test_79_percent_is_a_mistake_for_a_firm_80_percent(firm_card, variants) -> None:
    # The original failure: the all-debits detector fires at 79% because of rent and card spend.
    rebuilt = build_variants_for(firm_card, variants)
    outcome = _outcome(judge(firm_card, ALL_DEBITS, rebuilt), "outflow_ratio=0.79")

    assert outcome.status == "detector_failure"
    assert (outcome.expected, outcome.actual) == ("silent", "fired")


def test_79_percent_is_not_a_mistake_for_about_80_percent(card, variants) -> None:
    result = judge(card, ALL_DEBITS, variants)
    outcome = _outcome(result, "outflow_ratio=0.79")

    assert outcome.status == "within_margin"
    assert outcome.actual == "fired"  # recorded, but either result is acceptable
    assert outcome not in result.detector_failures
    assert margin_hits(card, outcome.realized) == ("c4.min_outflow_ratio",)
    # The scoped detector stays silent there, which is equally acceptable.
    assert _outcome(judge(card, SCOPED, variants), "outflow_ratio=0.79").status == "within_margin"


def test_a_firm_threshold_mistake_is_still_caught(card, variants) -> None:
    assert card.param("c3.min_deposits").precision == "firm"

    result = judge(card, GT_DEPOSITS, variants)

    [failure] = result.detector_failures
    assert failure.variant.name == "n_deposits=4"
    assert (failure.expected, failure.actual) == ("fire", "silent")
    assert _outcome(judge(card, SCOPED, variants), "n_deposits=4").status == "pass"


def test_the_sweep_probes_just_outside_the_margin_never_inside(card, firm_card) -> None:
    ratios = {v.settings["outflow_ratio"] for v in plan_variants(card) if "outflow_ratio" in v.settings}
    firm_ratios = {v.settings["outflow_ratio"] for v in plan_variants(firm_card) if "outflow_ratio" in v.settings}

    assert {0.74, 0.86} <= ratios
    assert not [r for r in ratios if 0.75 <= r <= 0.85]
    assert {0.79, 0.8, 0.81} <= firm_ratios  # a firm threshold keeps exact boundaries


def build_variants_for(card, runs):
    """Re-judge the same built worlds under another card (the verdict is recomputed)."""
    from dataclasses import replace

    from redflag_sim.stage_a.oracle import expected_verdict

    return [replace(r, verdict=expected_verdict(card, r.realized)) for r in runs]


def _outcome(result, name):
    return next(o for o in result.outcomes if o.variant.name == name)
