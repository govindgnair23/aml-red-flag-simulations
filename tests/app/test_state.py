"""The card approval state machine."""

from __future__ import annotations

import pytest

from redflag_sim.app.state import InvalidTransition, allowed, transition


@pytest.mark.parametrize(
    ("state", "event", "new"),
    [
        ("draft", "confirm_meaning", "meaning_approved"),
        ("meaning_approved", "stage_a_passed", "behavior_review"),
        ("meaning_approved", "stage_a_failed", "needs_attention"),
        ("needs_attention", "stage_a_passed", "behavior_review"),
        ("behavior_review", "approve", "approved"),
        ("approved", "edit", "meaning_approved"),
        ("behavior_review", "edit", "meaning_approved"),
        ("draft", "edit", "draft"),
        ("needs_attention", "exclude", "excluded"),
    ],
)
def test_allowed_transitions(state: str, event: str, new: str) -> None:
    assert transition(state, event) == new


@pytest.mark.parametrize(
    ("state", "event"),
    [
        ("draft", "approve"),
        ("meaning_approved", "approve"),
        ("needs_attention", "approve"),
        ("draft", "stage_a_passed"),
        ("approved", "approve"),
        ("approved", "confirm_meaning"),
        ("excluded", "edit"),
    ],
)
def test_out_of_order_steps_are_refused(state: str, event: str) -> None:
    assert not allowed(state, event)
    with pytest.raises(InvalidTransition):
        transition(state, event)
