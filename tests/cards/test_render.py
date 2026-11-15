"""Plain-language card sentence with editable parameter fields."""

from __future__ import annotations

from pathlib import Path

import pytest

from redflag_sim.cards import load_card
from redflag_sim.cards.render import ParamField, format_value, render_card, render_text
from redflag_sim.cards.schema import set_param

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("flag_id", ["rf_cash_structuring", "rf_funnel_account"])
def test_sentence_contains_every_param_value(flag_id: str) -> None:
    card = load_card(REPO / "cards" / flag_id)

    text = render_text(card)

    for c in card.conditions:
        for p in c.params.values():
            assert format_value(p) in text, (c.id, p)


def test_cash_structuring_sentence() -> None:
    card = load_card(REPO / "cards" / "rf_cash_structuring")

    text = render_text(card)

    assert "$8,000" in text
    assert "$10,000" in text
    assert "at least 3" in text
    assert "5 calendar days" in text


def test_render_marks_editable_fields() -> None:
    card = load_card(REPO / "cards" / "rf_cash_structuring")

    lines = render_card(card)

    fields = [seg for line in lines for seg in line.segments if isinstance(seg, ParamField)]
    refs = {f.ref for f in fields}
    assert {"c2.min_amount", "c2.ctr_threshold", "c3.min_count", "c4.max_days"} <= refs
    window = next(f for f in fields if f.ref == "c4.max_days")
    assert window.param.why
    assert [line.condition_id for line in lines] == [c.id for c in card.conditions]


def test_semantics_change_rerenders_window() -> None:
    card = load_card(REPO / "cards" / "rf_cash_structuring")

    rolling = set_param(card, "c4.max_days", semantics="rolling_hours")

    c4 = next(line for line in render_card(rolling) if line.condition_id == "c4")
    assert "5 days (counted from the exact time)" in c4.text
    assert "hours" not in c4.text
    assert "calendar days" not in c4.text
