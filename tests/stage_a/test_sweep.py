"""Variant sweep: planted detector mistakes are caught by the sweep and missed by near-misses.

These planted-mistake tests are the success criterion for the sweep (origin doc, R31).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from redflag_sim.cards import load_card
from redflag_sim.stage_a.examples import run_example
from redflag_sim.stage_a.pipeline import evaluate
from redflag_sim.stage_a.sweep import build_variants, judge, plan_variants

REPO = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).with_name("fixtures")
CARD_DIR = REPO / "cards" / "rf_cash_structuring"
CORRECT = FIXTURES / "structuring_calendar.sql"
LTE = FIXTURES / "structuring_lte.sql"
ROLLING = FIXTURES / "structuring_rolling.sql"


@pytest.fixture(scope="module")
def card():
    return load_card(CARD_DIR)


@pytest.fixture(scope="module")
def variants(card, tmp_path_factory):
    return build_variants(card, FIXTURES / "structuring_positive.py", tmp_path_factory.mktemp("variants"))


@pytest.fixture(scope="module")
def near_miss_runs(card, tmp_path_factory):
    """The card's committed single-condition examples (non-parameterized)."""
    out = tmp_path_factory.mktemp("examples")
    return {
        script.stem: run_example(script, out / script.stem)
        for script in sorted((CARD_DIR / "examples").glob("*.py"))
    }


def test_sweep_has_enough_variants(variants) -> None:
    assert len(variants) >= 20
    assert all(v.run.ok for v in variants), [v.run.error for v in variants if not v.run.ok]
    assert all(not v.mismatches for v in variants), [v.mismatches for v in variants if v.mismatches]


def test_correct_detector_passes_every_variant(card, variants) -> None:
    result = judge(card, CORRECT, variants)

    assert result.detector_failures == []
    assert result.example_failures == []
    judged = [o for o in result.outcomes if o.status == "pass"]
    assert len(judged) >= 20
    assert {o.expected for o in judged} == {"fire", "silent"}


def _both_kinds_pass_near_misses(card, detector, near_miss_runs) -> None:
    outcomes = evaluate(card, detector, near_miss_runs)
    assert [o.passed for o in outcomes] == [True] * len(outcomes), [(o.run.name, o.actual) for o in outcomes]


def test_lte_mistake_is_caught_by_the_sweep_and_missed_by_near_misses(card, variants, near_miss_runs) -> None:
    _both_kinds_pass_near_misses(card, LTE, near_miss_runs)

    result = judge(card, LTE, variants)

    assert result.detector_failures
    caught = {o.variant.settings.get("deposit_amount") for o in result.detector_failures}
    assert caught == {10000}
    assert all(o.variant.params == ("c2.ctr_threshold",) for o in result.detector_failures)


def test_rolling_window_mistake_is_caught_by_the_sweep_and_missed_by_near_misses(
    card, variants, near_miss_runs
) -> None:
    _both_kinds_pass_near_misses(card, ROLLING, near_miss_runs)

    result = judge(card, ROLLING, variants)

    assert result.detector_failures
    for o in result.detector_failures:
        assert "c4.max_days" in o.variant.params
        assert o.expected == "silent" and o.actual == "fired"
        assert o.realized["window_days"] > 5 and o.realized["window_days_hours"] < 120


def test_unconfirmed_calendar_semantics_raises_an_edge_question(card, variants) -> None:
    result = judge(card, CORRECT, variants)

    assert result.questions
    assert {q.ambiguous for q in result.questions} == {("c4.max_days",)}


def test_ignored_settings_are_example_failures_not_detector_failures(card, tmp_path) -> None:
    ignoring = tmp_path / "positive.py"
    ignoring.write_text(
        (FIXTURES / "structuring_positive.py").read_text().replace(
            "def build(settings=None):", "def build(settings=None):\n    settings = None"
        )
    )
    variants = build_variants(card, ignoring, tmp_path / "v", limit=6)

    result = judge(card, CORRECT, variants)

    assert result.example_failures
    assert result.detector_failures == []
    assert all(o.status in ("pass", "example_failure") for o in result.outcomes)


def test_plan_is_deterministic(card) -> None:
    first = plan_variants(card)
    again = plan_variants(card)

    assert first == again
    assert len({tuple(sorted(v.settings.items())) for v in first}) == len(first)


def test_build_is_deterministic(card, variants, tmp_path) -> None:
    again = build_variants(card, FIXTURES / "structuring_positive.py", tmp_path, limit=5)

    assert [(v.realized, v.verdict.expected) for v in again] == [
        (v.realized, v.verdict.expected) for v in variants[:5]
    ]


def test_funnel_card_plans_enough_variants() -> None:
    funnel = load_card(REPO / "cards" / "rf_funnel_account")

    variants = plan_variants(funnel)

    assert len(variants) >= 20
    assert {p for v in variants for p in v.params} >= {
        "c2.min_states", "c3.min_deposits", "c3.max_days", "c4.min_outflow_ratio", "c4.outflow_days",
    }
