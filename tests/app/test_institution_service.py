"""The institution profile in the app: unrunnable cards, versioned saves, the first step (R78–R82)."""

from __future__ import annotations

import shutil

import pytest
from stage_a.fakes import ScriptedModel

from redflag_sim.app.service import list_approved_cards
from redflag_sim.world.institution import Profile, save_profile

from .conftest import HEADERS, TOKEN, detector_replies, make_service

CARD = "rf_cash_structuring"


def _without(*codes) -> Profile:
    data = Profile.default().to_dict()
    data["offered"] = [c for c in data["offered"] if c not in codes]
    return Profile.from_dict(data)


@pytest.fixture
def approved(reviewed_home, tmp_path):
    home = tmp_path / "home"
    shutil.copytree(reviewed_home, home)
    service = make_service(home, ScriptedModel(replies=detector_replies()))
    session = service.open_session(TOKEN, HEADERS)
    for s in service.scenarios(CARD):
        service.answer_scenario(session, CARD, s.id, "agree")
    for question in service.questions(CARD):
        service.exclude_edge(session, CARD, question.id)
    service.approve(session, CARD)
    return service, session


def test_list_approved_cards_leaves_out_a_card_the_institution_cant_run(approved):
    service, _ = approved
    assert [c.card_id for c in list_approved_cards(service.paths)] == [CARD]
    save_profile(_without("CASH_DEPOSIT"), service.paths.institution)
    assert list_approved_cards(service.paths) == []
    reasons = service.unrunnable_cards()
    assert list(reasons) == [CARD] and "cash deposits" in reasons[CARD][0]
    assert service.card_state(CARD) == "approved"  # never reopened (R79)
