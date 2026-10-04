from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from redflag_sim.cards import CardError, dump_card, load_card, set_status
from redflag_sim.cards.schema import Card

REPO = Path(__file__).resolve().parents[2]

MINIMAL = {
    "id": "rf_example",
    "version": 1,
    "status": "draft",
    "source": {"document": "Doc", "citation": "Cite", "text": "Text"},
    "conditions": [
        {"id": "c1", "text": "Cash deposits", "rule": "code = 'CASH_DEPOSIT'"},
        {"id": "c2", "text": "Under threshold", "rule": "amount < 10000"},
    ],
    "required_fields": ["transactions.code", "transactions.amount"],
    "variation_dimensions": [{"name": "n_deposits", "range": [3, 8]}],
}


def _write(tmp_path: Path, data: dict) -> Path:
    path = tmp_path / "card.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    return path


@pytest.mark.parametrize("flag_id", ["rf_cash_structuring", "rf_funnel_account"])
def test_repo_cards_load(flag_id: str) -> None:
    card = load_card(REPO / "cards" / flag_id / "card.yaml")

    assert card.id == flag_id
    assert card.conditions
    assert card.variation_dimensions


def test_load_card_from_directory(tmp_path: Path) -> None:
    _write(tmp_path, MINIMAL)

    assert load_card(tmp_path).id == "rf_example"


def test_profile_reference_and_params_round_trip(tmp_path: Path) -> None:
    data = dict(MINIMAL)
    data["conditions"] = [
        {
            "id": "c1",
            "text": "Monthly cash well above baseline",
            "rule": "monthly_cash > profile.retail.monthly_cash.mean + k * profile.retail.monthly_cash.sd",
            "params": {"k": {"range": [2, 4], "default": 3}},
        }
    ]
    card = load_card(_write(tmp_path, data))

    condition = card.conditions[0]
    assert condition.profile_refs == ("profile.retail.monthly_cash.mean", "profile.retail.monthly_cash.sd")
    assert condition.params["k"].range == (2, 4)
    assert condition.params["k"].default == 3

    out = tmp_path / "again.yaml"
    dump_card(card, out)
    assert load_card(out) == card


def test_duplicate_condition_id_rejected(tmp_path: Path) -> None:
    data = dict(MINIMAL)
    data["conditions"] = [{"id": "c1", "text": "a"}, {"id": "c1", "text": "b"}]

    with pytest.raises(CardError, match="duplicate condition id"):
        load_card(_write(tmp_path, data))


def test_required_field_must_be_export_column(tmp_path: Path) -> None:
    data = dict(MINIMAL)
    data["required_fields"] = ["transactions.amount", "transactions.typology"]

    with pytest.raises(CardError, match="transactions.typology"):
        load_card(_write(tmp_path, data))


def test_unknown_status_rejected(tmp_path: Path) -> None:
    data = dict(MINIMAL, status="approved-ish")

    with pytest.raises(CardError, match="status"):
        load_card(_write(tmp_path, data))


def test_variation_dimension_needs_range_or_values(tmp_path: Path) -> None:
    data = dict(MINIMAL, variation_dimensions=[{"name": "n_deposits"}])

    with pytest.raises(CardError, match="n_deposits"):
        load_card(_write(tmp_path, data))


def test_missing_required_key_rejected(tmp_path: Path) -> None:
    data = {k: v for k, v in MINIMAL.items() if k != "conditions"}

    with pytest.raises(CardError, match="conditions"):
        load_card(_write(tmp_path, data))


def test_with_status_returns_updated_copy() -> None:
    card = Card.from_dict(MINIMAL)

    approved = card.with_status("conditions_approved")
    assert approved.status == "conditions_approved"
    assert card.status == "draft"


def test_set_status_changes_only_the_status_line(tmp_path: Path) -> None:
    path = tmp_path / "card.yaml"
    original = yaml.safe_dump({**MINIMAL, "status": "conditions_approved"}, sort_keys=False)
    path.write_text(original)

    card = set_status(path, "needs_attention")

    assert card.status == "needs_attention"
    changed = [(a, b) for a, b in zip(original.splitlines(), path.read_text().splitlines(), strict=True) if a != b]
    assert changed == [("status: conditions_approved", "status: needs_attention")]


def test_depends_on_round_trips_and_gives_transitive_dependents(tmp_path: Path) -> None:
    data = dict(MINIMAL)
    data["conditions"] = [
        {"id": "c1", "text": "a"},
        {"id": "c2", "text": "b", "depends_on": ["c1"]},
        {"id": "c3", "text": "c", "depends_on": ["c2"]},
        {"id": "c4", "text": "d"},
    ]
    card = load_card(_write(tmp_path, data))

    assert card.condition("c2").depends_on == ("c1",)
    assert card.dependents("c1") == ("c2", "c3")
    assert card.dependents("c4") == ()
    out = tmp_path / "again.yaml"
    dump_card(card, out)
    assert load_card(out) == card


@pytest.mark.parametrize("deps", [["c9"], ["c2"]])
def test_depends_on_must_name_an_earlier_condition(tmp_path: Path, deps: list[str]) -> None:
    data = dict(MINIMAL)
    data["conditions"] = [{"id": "c1", "text": "a", "depends_on": deps}, {"id": "c2", "text": "b"}]

    with pytest.raises(CardError, match="depends_on"):
        load_card(_write(tmp_path, data))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"version": "one"}, "version"),
        ({"source": {"document": "Doc"}}, "source"),
        ({"conditions": ["c1"]}, "condition"),
        ({"conditions": "c1"}, "conditions must be a list"),
        ({"variation_dimensions": [{"name": "n", "range": ["a", "b"]}]}, "range"),
        ({"variation_dimensions": ["n"]}, "mapping"),
    ],
)
def test_malformed_values_raise_card_error(tmp_path: Path, change: dict, message: str) -> None:
    with pytest.raises(CardError, match=message):
        load_card(_write(tmp_path, {**MINIMAL, **change}))
