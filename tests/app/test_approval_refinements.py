"""Approval refinements in the app: scope/precision gates and migration (R62, R63), the change warning
and carried-over answers (R65)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import yaml
from stage_a.fakes import ScriptedModel

from redflag_sim.app import jobs
from redflag_sim.app.service import (
    CHANGE_WARNING,
    ChangeNeedsConfirmation,
    NotAllowed,
    list_approved_cards,
)

from .conftest import HEADERS, REPO, TOKEN, detector_replies, make_service

CARD = "rf_cash_structuring"


def strip_answers(card_yaml: Path) -> None:
    """Rewrite a card as it was before scopes and precisions existed (same version)."""
    raw = yaml.safe_load(card_yaml.read_text())
    for c in raw["conditions"]:
        c.pop("scope", None)
        for p in (c.get("params") or {}).values():
            for key in ("precision", "margin", "precision_why"):
                p.pop(key, None)
    card_yaml.write_text(yaml.safe_dump(raw, sort_keys=False))


@pytest.fixture
def reviewed(reviewed_home, tmp_path):
    home = tmp_path / "home"
    shutil.copytree(reviewed_home, home)
    service = make_service(home, ScriptedModel(replies=detector_replies()))
    return service, service.open_session(TOKEN, HEADERS)


@pytest.fixture
def legacy_draft(tmp_path):
    service = make_service(tmp_path / "home")
    session = service.open_session(TOKEN, HEADERS)
    source = tmp_path / "src" / "rf_funnel_account"
    shutil.copytree(REPO / "cards" / "rf_funnel_account", source)
    strip_answers(source / "card.yaml")
    service.import_card(session, source)
    return service, session, "rf_funnel_account"


# --------------------------------------------------------------------- migration and gates
def test_a_legacy_card_loads_and_meaning_asks_before_confirming(legacy_draft) -> None:
    service, session, card_id = legacy_draft

    missing = service.unanswered(card_id)
    assert "Condition 4: which transactions count?" in missing
    with pytest.raises(NotAllowed, match="Answer the open questions on Meaning"):
        service.confirm_meaning(session, card_id)

    service.set_scope(session, card_id, "c2", same_as="c1")
    service.set_scope(session, card_id, "c3", same_as="c1")
    service.set_scope(session, card_id, "c4", codes=["WIRE_OUT", "CASH_WITHDRAWAL", "ATM_WITHDRAWAL", "P2P_OUT"])
    for ref in ("c2.min_states", "c3.min_deposits", "c3.max_days", "c4.outflow_days"):
        service.edit_param(session, card_id, ref, precision="firm")
    service.edit_param(session, card_id, "c4.min_outflow_ratio", precision="approximate", margin=0.05)

    assert service.unanswered(card_id) == []
    assert service.card_state(card_id) == "draft"  # edits on a draft keep it a draft
    service.confirm_meaning(session, card_id)
    assert service.card_state(card_id) == "meaning_approved"
    assert service.card(card_id).margins() == {"c4.min_outflow_ratio": 0.05}


def test_a_legacy_card_past_draft_cannot_be_checked_or_approved_until_answered(reviewed) -> None:
    service, session = reviewed
    strip_answers(service.paths.card_dir(CARD) / "card.yaml")

    assert any(b.startswith("Answer on Meaning") for b in service.approval_blockers(CARD))
    service.store.run("UPDATE cards SET state = 'meaning_approved' WHERE id = ?", CARD)
    with pytest.raises(NotAllowed, match="before running the check"):
        service.start_stage_a(session, CARD)


def test_an_approved_legacy_card_stays_usable(reviewed) -> None:
    service, session = reviewed
    for s in service.scenarios(CARD):
        service.answer_scenario(session, CARD, s.id, "agree")
    for question in service.questions(CARD):
        service.exclude_edge(session, CARD, question.id)
    service.approve(session, CARD)
    strip_answers(service.paths.card_dir(CARD) / "card.yaml")  # same version, older shape

    assert [c.card_id for c in list_approved_cards(service.paths)] == [CARD]
    assert service.card(CARD).version == 1


def test_scope_and_precision_edits_go_through_the_state_machine(reviewed) -> None:
    service, session = reviewed

    service.edit_param(session, CARD, "c2.min_amount", precision="approximate", margin=200)

    assert service.card(CARD).version == 2
    assert service.card_state(CARD) == "meaning_approved"
    assert service.card(CARD).status == "meaning_approved"  # mirrored to YAML by the state machine
    edited = [a for a in service.audit(CARD) if a["event"] == "edited"]
    assert edited[-1]["record"]["precision"] == "approximate"


# ------------------------------------------------------------------- R65: warning, carry-over
def test_an_edge_answer_that_changes_the_card_needs_confirmation(reviewed) -> None:
    service, session = reviewed
    [question] = service.questions(CARD)

    assert service.edge_answer_changes_card(CARD, question.id, "yes")
    assert not service.edge_answer_changes_card(CARD, question.id, "not_sure")
    with pytest.raises(ChangeNeedsConfirmation) as refused:
        service.answer_edge(session, CARD, question.id, "yes")
    assert str(refused.value) == CHANGE_WARNING == (
        "This answer changes what the red flag means, so the check will run again.")
    assert service.card(CARD).version == 1  # nothing changed
    with pytest.raises(ChangeNeedsConfirmation):
        service.exclude_edge(session, CARD, question.id, (1, 4))

    service.answer_edge(session, CARD, question.id, "not_sure")  # does not change the card: no warning
    service.answer_edge(session, CARD, question.id, "yes", confirm_change=True)
    assert service.card(CARD).version == 2


def test_agreed_scenarios_carry_over_after_a_re_check(reviewed) -> None:
    service, session = reviewed
    scenarios = service.scenarios(CARD)
    assert len(scenarios) >= 3
    *agreed, unsure = scenarios
    for s in agreed:
        service.answer_scenario(session, CARD, s.id, "agree")
    service.answer_scenario(session, CARD, unsure.id, "not_sure")
    # Pretend one agreed scenario's expected result was different on version 1: it must not carry over.
    changed = agreed[-1]
    row = service.store.one("SELECT summary FROM stage_a WHERE card_id = ? AND card_version = 1", CARD)
    summary = json.loads(row["summary"])
    for d in summary["scenarios"]:
        if d["id"] == changed.id:
            d["expected"] = "silent" if d["expected"] == "fire" else "fire"
    service.store.run("UPDATE stage_a SET summary = ? WHERE card_id = ? AND card_version = 1",
                      json.dumps(summary), CARD)

    [question] = service.questions(CARD)
    service.answer_edge(session, CARD, question.id, "no", confirm_change=True)  # confirms calendar days: v2
    service.start_stage_a(session, CARD)
    jobs.run_pending(service)
    assert service.card_state(CARD) == "behavior_review"
    assert service.card(CARD).version == 2

    answers = {r["key"]: r for r in service.answers(CARD)}
    carried = {k for k, r in answers.items() if r["record"].get("carried_from") == 1}
    v2 = {s.id for s in service.scenarios(CARD)}
    assert carried == {s.id for s in agreed[:-1]} & v2
    assert carried  # at least the main example
    assert unsure.id not in answers and changed.id not in answers
    assert any(a["event"] == "answers_carried_over" for a in service.audit(CARD))
    blockers = service.approval_blockers(CARD)
    assert not any(s_id in " ".join(blockers) for s_id in carried)
