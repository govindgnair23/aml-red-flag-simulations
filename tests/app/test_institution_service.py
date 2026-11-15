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


# --------------------------------------------------------------------- versioned saves
@pytest.fixture
def fresh(tmp_path):
    service = make_service(tmp_path / "home", institution_confirmed=False)
    return service, service.open_session(TOKEN, HEADERS)


def _p2p(limit: int) -> Profile:
    data = Profile.default().to_dict()
    data["limits"]["P2P_OUT"] = {"individual": {"daily": limit}, "business": {"daily": 10000}}
    return Profile.from_dict(data)


def test_the_default_profile_shows_until_one_is_saved(fresh):
    service, _ = fresh
    assert service.institution() == Profile.default()
    assert not service.institution_confirmed()


def test_save_bumps_the_version_writes_the_yaml_and_audits_old_and_new(fresh):
    from redflag_sim.world.institution import load_profile

    service, session = fresh
    assert service.save_institution(session, _p2p(3000)) == 1
    assert service.save_institution(session, _p2p(4000)) == 2
    saved = load_profile(service.paths.institution)
    assert saved.version == 2 and saved.limit("P2P_OUT", "individual").daily == 4000
    assert service.institution() == saved
    rows = [r for r in service.audit("institution") if r["event"] == "institution_saved"]
    assert [r["card_version"] for r in rows] == [1, 2]
    assert rows[1]["record"]["old"]["limits"]["P2P_OUT"]["individual"]["daily"] == 3000
    assert rows[1]["record"]["new"]["limits"]["P2P_OUT"]["individual"]["daily"] == 4000


def test_a_save_is_refused_while_a_job_runs_and_when_nothing_changed(fresh):
    from redflag_sim.app import jobs
    from redflag_sim.app.service import NotAllowed

    service, session = fresh
    service.save_institution(session, _p2p(3000))
    with pytest.raises(NotAllowed, match="nothing changed"):
        service.save_institution(session, _p2p(3000))
    jobs.submit(service.store, "diagnostic_sleep", payload={"seconds": 0})
    with pytest.raises(NotAllowed, match="wait for the running check to finish"):
        service.save_institution(session, _p2p(5000))


def test_a_save_needs_a_session(fresh):
    from redflag_sim.app.service import NotAllowed, Session

    service, _ = fresh
    with pytest.raises(NotAllowed, match="launcher"):
        service.save_institution(Session("forged"), _p2p(3000))
    with pytest.raises(NotAllowed, match="launcher"):
        service.confirm_institution(None)


def test_checks_are_blocked_until_the_institution_is_confirmed(fresh, tmp_path):
    from redflag_sim.app.service import NotAllowed

    from .conftest import CASH

    service, session = fresh
    source = tmp_path / "src" / CARD
    shutil.copytree(CASH, source)
    service.import_card(session, source)
    service.confirm_meaning(session, CARD)
    with pytest.raises(NotAllowed, match="Set up the institution first"):
        service.start_stage_a(session, CARD)
    service.confirm_institution(session)
    assert service.institution_confirmed()
    assert service.paths.institution.is_file()  # the defaults are saved on confirmation
    assert service.institution().version == 1
    assert service.start_stage_a(session, CARD)


def test_change_effects_list_cards_that_would_become_unrunnable(approved):
    service, _ = approved
    effects = service.institution_change_effects(_without("CASH_DEPOSIT"))
    assert list(effects) == [CARD]
    assert service.institution_change_effects(_without("WIRE_OUT")) == {}


def test_a_corrupt_profile_raises_a_profile_error(fresh):
    from redflag_sim.world.institution import ProfileError

    service, _ = fresh
    service.paths.institution.parent.mkdir(parents=True, exist_ok=True)
    service.paths.institution.write_text("limits: {ATM_WITHDRAWAL: {trust: {daily: 5}}}\n")
    with pytest.raises(ProfileError, match="trust"):
        service.institution()


def test_jobs_build_under_a_snapshot_of_the_saved_profile(fresh, monkeypatch):
    from redflag_sim.app import jobs
    from redflag_sim.institution_runtime import INSTITUTION_ENV, active_profile

    service, session = fresh
    service.save_institution(session, _p2p(3000))
    seen = {}

    def handler(job):
        seen["env"] = __import__("os").environ.get(INSTITUTION_ENV)
        seen["profile"] = active_profile()
        service.paths.institution.write_text("not: [valid\n")  # a save mid-job can't reach this job
        seen["after"] = active_profile()
        return None, "test"

    monkeypatch.setattr(service, "run_stage_a_job", handler)
    job_id = jobs.submit(service.store, "stage_a", card_id=None, payload={})
    jobs.run_pending(service)
    assert jobs.get(service.store, job_id)["error"] == ""
    assert seen["env"] and seen["env"] != str(service.paths.institution)
    assert seen["profile"] == seen["after"] == _p2p(3000).with_version(1)
    assert INSTITUTION_ENV not in __import__("os").environ


def test_a_job_fails_closed_on_a_corrupt_profile(fresh, monkeypatch):
    from redflag_sim.app import jobs

    service, _ = fresh
    service.paths.institution.parent.mkdir(parents=True, exist_ok=True)
    service.paths.institution.write_text("offered: [NOT_A_CODE]\n")
    monkeypatch.setattr(service, "run_stage_a_job", lambda job: (None, "test"))
    job_id = jobs.submit(service.store, "stage_a", card_id=None, payload={})
    jobs.run_pending(service)
    assert "NOT_A_CODE" in jobs.get(service.store, job_id)["error"]


def test_recheck_is_advised_when_a_new_profile_makes_skipped_variants_buildable(approved):
    service, _ = approved
    summary = service.stage_a_summary(CARD)
    assert summary["institution"]["sha256"] == service.institution().sha256()
    assert service.recheck_advised(CARD) is None
    # Pretend the check ran under a profile without cash deposits, which left a variant unbuilt.
    off = _without("CASH_DEPOSIT")
    summary["institution"] = {"version": 9, "sha256": off.sha256()}
    summary["not_buildable"] = [{"n_deposits": 3}]
    service.store.run("UPDATE stage_a SET summary = ? WHERE card_id = ?", __import__("json").dumps(summary), CARD)
    assert "Run the check again" in service.recheck_advised(CARD)
    assert service.card_state(CARD) == "approved"


def test_reset_saves_the_defaults_as_the_next_version_and_audits(fresh):
    from redflag_sim.app import jobs
    from redflag_sim.app.service import NotAllowed

    service, session = fresh
    service.save_institution(session, _p2p(3000))
    service.save_institution(session, _p2p(4000))
    service.paths.institution.write_text("offered: [broken\n")
    assert service.reset_institution(session) == 3
    assert service.institution() == Profile.default().with_version(3)
    assert [r["event"] for r in service.audit("institution")][-1] == "institution_reset"
    jobs.submit(service.store, "diagnostic_sleep", payload={"seconds": 0})
    with pytest.raises(NotAllowed):
        service.reset_institution(session)


def test_versions_never_repeat_even_if_the_file_goes_missing(fresh):
    service, session = fresh
    service.save_institution(session, _p2p(3000))
    service.paths.institution.unlink()
    assert service.save_institution(session, _p2p(4000)) == 2
