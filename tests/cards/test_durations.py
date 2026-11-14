"""Durations are shown in days; hours only below a day (R66). Display only."""

from __future__ import annotations

from pathlib import Path

import pytest

from redflag_sim.cards import load_card, set_param
from redflag_sim.cards.render import SEMANTICS_WORDS, format_days, format_duration, render_text

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("hours, shown", [
    (168, "7 days"),
    (135, "5 days and 15 hours"),
    (18, "18 hours"),
    (24, "1 day"),
    (25, "1 day and 1 hour"),
    (1, "1 hour"),
    (111.5, "4 days and 15.5 hours"),
    (720, "30 days"),
])
def test_format_duration(hours, shown) -> None:
    assert format_duration(hours) == shown


def test_format_days_uses_the_same_rule() -> None:
    assert format_days(7) == "7 days"
    assert format_days(0.5) == "12 hours"


def test_rolling_windows_render_in_days_and_stored_values_do_not_change() -> None:
    card = load_card(REPO / "cards" / "rf_funnel_account")

    text = render_text(card)

    assert "30 days (counted from the exact time)" in text
    assert "7 days (counted from the exact time)" in text
    assert "hours" not in text
    assert card.param("c3.max_days").value == 30 and card.param("c3.max_days").semantics == "rolling_hours"


def test_calendar_vs_rolling_is_explained_in_plain_words() -> None:
    assert SEMANTICS_WORDS["calendar_days"] == "counted by calendar date (Monday to Sunday is 7 days)"
    assert SEMANTICS_WORDS["rolling_hours"] == "counted from the exact time (Monday 5 pm to the next Monday 5 pm)"


def test_approximate_thresholds_render_with_their_margin() -> None:
    card = load_card(REPO / "cards" / "rf_funnel_account")

    assert "at least about 80% (give or take 5 points)" in render_text(card)
    firm = set_param(card, "c4.min_outflow_ratio", precision="firm")
    assert "at least 80% of" in render_text(firm)
