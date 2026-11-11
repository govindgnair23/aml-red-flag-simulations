"""Structured card parameters: typed thresholds, templates and linked dimensions (R29)."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
import yaml

from redflag_sim.cards import CardError, dump_card, load_card
from redflag_sim.cards.schema import Card, set_param

REPO = Path(__file__).resolve().parents[2]
CARDS = ("rf_cash_structuring", "rf_funnel_account")

PARAMS = {
    "id": "rf_params",
    "version": 2,
    "status": "draft",
    "source": {"document": "Doc", "citation": "Cite", "text": "Text"},
    "conditions": [
        {"id": "c1", "text": "Cash deposits", "template": "The deposits are cash deposits."},
        {
            "id": "c2",
            "text": "At least 3 deposits",
            "template": "At least {min_count} deposits within {max_days}.",
            "params": {
                "min_count": {"value": 3, "comparison": ">=", "unit": "count", "why": "a burst"},
                "max_days": {
                    "value": 5, "comparison": "<=", "unit": "days", "semantics": "calendar_days",
                    "why": "close together",
                },
            },
            "depends_on": ["c1"],
        },
    ],
    "required_fields": ["transactions.code", "transactions.amount"],
    "variation_dimensions": [
        {"name": "n_deposits", "range": [3, 8], "param": "c2.min_count",
         "measure": {"stat": "count", "code": "CASH_DEPOSIT"}},
        {"name": "window_days", "range": [1, 5], "param": "c2.max_days",
         "measure": {"stat": "span_days", "code": "CASH_DEPOSIT"}},
        {"name": "n_branches", "range": [1, 4]},
    ],
}


def _data(**changes) -> dict:
    data = copy.deepcopy(PARAMS)
    data.update(changes)
    return data


def test_typed_params_load() -> None:
    card = Card.from_dict(_data())

    p = card.condition("c2").params["max_days"]
    assert (p.value, p.comparison, p.unit, p.semantics, p.why) == (5, "<=", "days", "calendar_days", "close together")
    assert card.condition("c2").template.startswith("At least")
    assert card.dimension("n_deposits").params == ("c2.min_count",)
    assert card.dimension("n_branches").params == ()
    assert card.param("c2.min_count").value == 3


@pytest.mark.parametrize("flag_id", CARDS)
def test_migrated_cards_have_typed_params_and_links(flag_id: str) -> None:
    card = load_card(REPO / "cards" / flag_id)

    typed = [p for c in card.conditions for p in c.params.values()]
    assert typed and all(p.value is not None and p.comparison and p.unit and p.why for p in typed)
    assert all(c.template for c in card.conditions)
    linked = [d for d in card.variation_dimensions if d.params]
    assert linked
    for d in linked:
        for ref in d.params:
            card.param(ref)  # resolves


def test_cash_structuring_window_is_calendar_days() -> None:
    card = load_card(REPO / "cards" / "rf_cash_structuring")

    assert card.param("c4.max_days").semantics == "calendar_days"
    assert card.param("c2.ctr_threshold").comparison == "<"


def test_template_with_unknown_param_is_rejected() -> None:
    data = _data()
    data["conditions"][1]["template"] = "At least {min_cnt} deposits."

    with pytest.raises(CardError, match="min_cnt"):
        Card.from_dict(data)


def test_dimension_linked_to_unknown_param_is_rejected() -> None:
    data = _data()
    data["variation_dimensions"][0]["param"] = "c2.nope"

    with pytest.raises(CardError, match="c2.nope"):
        Card.from_dict(data)


def test_dimension_linked_to_unknown_condition_is_rejected() -> None:
    data = _data()
    data["variation_dimensions"][0]["param"] = "c9.min_count"

    with pytest.raises(CardError, match="c9.min_count"):
        Card.from_dict(data)


@pytest.mark.parametrize(
    ("field", "bad", "match"),
    [
        ("comparison", "≈", "comparison"),
        ("unit", "parsecs", "unit"),
        ("semantics", "lunar_days", "semantics"),
    ],
)
def test_unknown_vocabulary_is_rejected(field: str, bad: str, match: str) -> None:
    data = _data()
    data["conditions"][1]["params"]["max_days"][field] = bad

    with pytest.raises(CardError, match=match):
        Card.from_dict(data)


def test_typed_param_needs_comparison_and_unit() -> None:
    data = _data()
    del data["conditions"][1]["params"]["min_count"]["comparison"]

    with pytest.raises(CardError, match="comparison"):
        Card.from_dict(data)


def test_unknown_measure_stat_is_rejected() -> None:
    data = _data()
    data["variation_dimensions"][0]["measure"] = {"stat": "vibes"}

    with pytest.raises(CardError, match="vibes"):
        Card.from_dict(data)


def test_round_trip_preserves_params_and_links(tmp_path: Path) -> None:
    card = Card.from_dict(_data())
    dump_card(card, tmp_path / "card.yaml")

    again = load_card(tmp_path)

    assert again == card
    assert yaml.safe_load((tmp_path / "card.yaml").read_text())["variation_dimensions"][0]["param"] == "c2.min_count"


@pytest.mark.parametrize("flag_id", CARDS)
def test_repo_cards_round_trip(tmp_path: Path, flag_id: str) -> None:
    card = load_card(REPO / "cards" / flag_id)
    dump_card(card, tmp_path / "card.yaml")

    assert load_card(tmp_path) == card


def test_set_param_bumps_version_and_keeps_the_rest() -> None:
    card = Card.from_dict(_data())

    edited = set_param(card, "c2.min_count", 4)

    assert edited.version == card.version + 1
    assert edited.param("c2.min_count").value == 4
    assert edited.param("c2.max_days") == card.param("c2.max_days")
    assert card.param("c2.min_count").value == 3  # original unchanged


def test_set_param_can_change_semantics() -> None:
    card = Card.from_dict(_data())

    edited = set_param(card, "c2.max_days", semantics="rolling_hours")

    assert edited.param("c2.max_days").semantics == "rolling_hours"
    assert edited.param("c2.max_days").confirmed
    assert edited.version == card.version + 1


def test_set_param_validates() -> None:
    card = Card.from_dict(_data())

    with pytest.raises(CardError):
        set_param(card, "c2.nope", 4)
    with pytest.raises(CardError, match="semantics"):
        set_param(card, "c2.max_days", semantics="lunar_days")
    with pytest.raises(CardError, match="number"):
        set_param(card, "c2.min_count", "three")


def test_set_param_unchanged_value_keeps_version() -> None:
    card = Card.from_dict(_data())

    assert set_param(card, "c2.min_count", 3) is card
