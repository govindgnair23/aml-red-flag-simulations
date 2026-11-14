"""Condition scopes (R62) and firm/approximate thresholds (R63) on the card, plus migration."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
import yaml

from redflag_sim.cards import Card, CardError, dump_card_text, load_card, set_param, set_scope, unanswered
from redflag_sim.world.measure import select_rows

REPO = Path(__file__).resolve().parents[2]


def _raw(flag_id: str = "rf_funnel_account") -> dict:
    return yaml.safe_load((REPO / "cards" / flag_id / "card.yaml").read_text())


def _legacy(flag_id: str = "rf_funnel_account") -> dict:
    """The card as it was before scopes and precisions existed."""
    raw = _raw(flag_id)
    for c in raw["conditions"]:
        c.pop("scope", None)
        for p in (c.get("params") or {}).values():
            for key in ("precision", "margin", "precision_why"):
                p.pop(key, None)
    return raw


@pytest.mark.parametrize("flag_id", ["rf_funnel_account", "rf_cash_structuring"])
def test_repo_cards_answer_every_scope_and_precision(flag_id: str) -> None:
    card = load_card(REPO / "cards" / flag_id)

    assert unanswered(card) == []
    assert Card.from_dict(yaml.safe_load(dump_card_text(card))) == card


def test_funnel_c4_scope_and_margin() -> None:
    card = load_card(REPO / "cards" / "rf_funnel_account")

    scope = card.scope_of("c4")
    assert scope.direction == "debit"
    assert scope.codes == ("WIRE_OUT", "CASH_WITHDRAWAL", "ATM_WITHDRAWAL", "P2P_OUT")
    assert card.scope_of("c2") is None  # same_as c1, which adds no code filter
    assert card.margins() == {"c4.min_outflow_ratio": 0.05}
    assert card.param("c3.min_deposits").effective_margin == 0


def test_a_legacy_card_loads_and_lists_what_is_unanswered() -> None:
    card = Card.from_dict(_legacy())

    missing = dict(unanswered(card))
    assert {"c2", "c3", "c4"} <= set(missing)  # aggregate conditions without a scope
    assert "c1" not in missing  # no thresholds: nothing to count
    assert "c4.min_outflow_ratio" in missing and "c3.max_days" in missing
    assert all("YAML" not in text and "_" not in text for text in missing.values())
    assert card.margins() == {}  # unanswered behaves as firm


def test_set_scope_and_precision_bump_the_version() -> None:
    card = Card.from_dict(_legacy())

    scoped = set_scope(card, "c4", codes=["WIRE_OUT", "P2P_OUT"])
    assert scoped.version == card.version + 1
    assert scoped.condition("c4").scope.direction == "debit"
    same = set_scope(scoped, "c3", same_as="c1")
    assert same.condition("c3").scope.same_as == "c1"
    assert set_scope(same, "c3", same_as="c1") is same

    approx = set_param(same, "c4.min_outflow_ratio", precision="approximate", margin=0.05)
    assert approx.param("c4.min_outflow_ratio").effective_margin == 0.05
    firm = set_param(approx, "c4.min_outflow_ratio", precision="firm")
    assert firm.param("c4.min_outflow_ratio").margin is None
    assert firm.version == approx.version + 1


@pytest.mark.parametrize("codes, message", [
    (["WIRE_OUT", "WIRE_IN"], "only money coming in, or only money going out"),
    ([], "at least one"),
    (["NOT_A_CODE"], "unknown transaction codes"),
])
def test_set_scope_rejects_bad_checklists(codes, message) -> None:
    with pytest.raises(CardError, match=message):
        set_scope(Card.from_dict(_legacy()), "c4", codes=codes)


@pytest.mark.parametrize("edit, message", [
    ({"scope": {"direction": "debit", "codes": ["WIRE_IN"]}}, "is not a debit"),
    ({"scope": {"same_as": "c3"}}, "must be a condition it depends on"),
    ({"scope": {"direction": "sideways", "codes": ["WIRE_OUT"]}}, "direction must be credit or debit"),
])
def test_loader_rejects_bad_scopes(edit, message) -> None:
    raw = _raw()
    raw["conditions"][3].update(edit)
    with pytest.raises(CardError, match=message):
        Card.from_dict(raw)


@pytest.mark.parametrize("param, message", [
    ({"precision": "approximate"}, "positive margin"),
    ({"precision": "firm", "margin": 0.05}, "firm threshold has no margin"),
    ({"precision": "roughly", "margin": 0.05}, "unknown precision"),
    ({"margin": 0.05}, "needs precision: approximate"),
    ({"precision": "approximate", "margin": 0.6}, "ratio margin is a share"),
])
def test_loader_rejects_bad_precisions(param, message) -> None:
    raw = _legacy()
    raw["conditions"][3]["params"]["min_outflow_ratio"].update(param)
    with pytest.raises(CardError, match=message):
        Card.from_dict(raw)


def test_codes_and_roundness_rules_cannot_be_approximate() -> None:
    raw = _legacy("rf_cash_structuring")
    bad = copy.deepcopy(raw)
    bad["conditions"][1]["params"]["ctr_threshold"].update(comparison="multiple_of", precision="firm")
    with pytest.raises(CardError, match="only numeric thresholds"):
        Card.from_dict(bad)


def test_measure_scope_filters_one_direction_only() -> None:
    card = load_card(REPO / "cards" / "rf_funnel_account")
    spec = card.measure_for(card.dimension("outflow_ratio"))
    rows = [
        {"code": "CASH_DEPOSIT", "direction": "credit"},
        {"code": "WIRE_OUT", "direction": "debit"},
        {"code": "CARD_PURCHASE", "direction": "debit"},
        {"code": "BILL_PAY", "direction": "debit"},
    ]

    assert [r["code"] for r in select_rows(rows, spec)] == ["CASH_DEPOSIT", "WIRE_OUT"]
