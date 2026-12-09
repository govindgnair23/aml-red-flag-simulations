"""Customer segments in the app: store, approve, check and run gate (R83, R88, R92a, R94, R94a, R96, R96a).

``check_segments`` is replaced by a fake that returns fixed clashes, so no detector runs here
except in the one end-to-end run (``needs_os_sandbox``).
"""

from __future__ import annotations

import dataclasses
import json
from datetime import date
from pathlib import Path
from typing import ClassVar

import pytest
from stage_b.conftest import _simple_card

from redflag_sim.app import jobs
from redflag_sim.app.evidence_pack import sha256_file
from redflag_sim.app.service import AppError, NeedsWidening, NotAllowed, Service
from redflag_sim.app.store import AppPaths, now
from redflag_sim.cards import dump_card
from redflag_sim.segments import checks
from redflag_sim.segments.builtin import BUILTIN
from redflag_sim.segments.checks import Clash
from redflag_sim.segments.template import Range, SegmentTemplate
from redflag_sim.segments.vocabulary import SETTINGS
from redflag_sim.stage_a.backends import BackendError
from redflag_sim.world.institution import Profile

from .conftest import HEADERS, PORT, TOKEN, needs_os_sandbox
from .test_runs_service import approve_directly

STRUCT, FUNNEL, FOREIGN = "rf_cash_structuring", "rf_funnel_account", "rf_foreign_wires"
RETAIL, BUSINESS = "retail_salaried", "small_business"
START, END = date(2024, 7, 1), date(2025, 6, 30)


class CountingAuthor:
    """An author that records every call (none expected)."""

    label = "counting"
    calls: ClassVar[list[str]] = []

    def run(self, **kwargs):
        CountingAuthor.calls.append("run")
        return "done"


def _factory():
    CountingAuthor.calls.append("made")
    return CountingAuthor()


class FakeChecks:
    """Stands in for ``checks.check_segments``: returns the fixed clashes that apply to the templates."""

    def __init__(self) -> None:
        self.clashes: list[Clash] = []
        self.calls: list[tuple[list[str], list[tuple[str, int]]]] = []

    def __call__(self, detectors, templates, institution, work_dir, **kwargs):
        ids = {t.segment_id for t in templates}
        self.calls.append((sorted(d.flag_id for d in detectors),
                           sorted((t.segment_id, t.version) for t in templates)))
        out = []
        for c in self.clashes:
            if (len(c.segment_ids) == 1 and c.segment_ids[0] in ids) or (
                    len(c.segment_ids) > 1 and set(c.segment_ids) == ids):
                out.append(c)
        return out


@pytest.fixture(autouse=True)
def fixed_seed(monkeypatch):
    from redflag_sim.app import service as service_module

    ids = iter(f"run_20261205T120000Z_{i:04x}" for i in range(100))
    monkeypatch.setattr(service_module, "new_run_id", lambda: next(ids))
    monkeypatch.setattr(service_module.secrets, "randbelow", lambda n: 77)


@pytest.fixture
def fake_checks(monkeypatch):
    fake = FakeChecks()
    monkeypatch.setattr(checks, "check_segments", fake)
    return fake


@pytest.fixture
def svc(tmp_path, fake_checks):
    CountingAuthor.calls = []
    service = Service(AppPaths(tmp_path / "home"), token=TOKEN, port=PORT, author_factory=_factory)
    service.store.set_setting("institution_confirmed", True)
    return service, service.open_session(TOKEN, HEADERS)


def _foreign_card(service: Service) -> None:
    """An approved card that needs wires sent abroad (test setup, as ``approve`` leaves it)."""
    card = _simple_card(FOREIGN, "WIRE_OUT", "debit")
    dims = list(card.variation_dimensions)
    dims[0] = dataclasses.replace(dims[0], measure={**dims[0].measure, "counterparty_country": "IR"})
    card = dataclasses.replace(card, variation_dimensions=tuple(dims))
    target = service.paths.card_dir(FOREIGN)
    target.mkdir(parents=True)
    dump_card(card, target)
    (target / "detector.sql").write_text("SELECT 1 WHERE FALSE\n")
    digest = sha256_file(target / "detector.sql")
    service.store.run(
        "INSERT INTO cards(id, state, version, triage, reason, stage_a_version, detector_sha256, approved_version,"
        " approved_sha256, created, updated) VALUES (?, 'approved', 1, 'transactions', 'test', 1, ?, 1, ?, ?, ?)",
        FOREIGN, digest, digest, now(), now())


def _widened(template: SegmentTemplate) -> SegmentTemplate:
    data = template.to_dict()
    data["settings"]["foreign_wires_per_year"] = {"low": 1, "high": 4}
    data["settings"]["foreign_countries"] = ["MX"]
    data["planned_kinds"] = ["FOREIGN", "WIRE_OUT"]
    return SegmentTemplate.from_dict(data)


def _start(service, session, **overrides):
    values = {"flag_ids": [STRUCT], "n_episodes": 2, "period_start": START, "period_end": END,
              "segment_ids": [RETAIL]}
    values.update(overrides)
    return service.start_run(session, **values)


def _ready(service, session, *segments, flags=(STRUCT,)):
    """Approve cards (directly) and segments, and run their checks."""
    for flag in flags:
        if flag == FOREIGN:
            _foreign_card(service)
        else:
            approve_directly(service, flag)
    for segment_id in segments:
        service.approve_segment(session, segment_id)
    jobs.run_pending(service)


def _check_jobs(service) -> list[dict]:
    return service.store.all("SELECT * FROM jobs WHERE kind = 'segment_check' ORDER BY id")


def _nothing_created(service):
    assert service.runs() == []
    assert service.store.all("SELECT id FROM jobs WHERE kind = 'stage_b'") == []


# ------------------------------------------------------------------ store, versions, built-ins
def test_builtins_appear_as_drafts_needing_one_approval(svc):
    service, session = svc
    rows = {r["segment_id"]: r for r in service.segments()}
    assert set(rows) == set(BUILTIN)
    assert all(r["state"] == "draft" and r["version"] == 1 and r["approved_version"] is None for r in rows.values())
    assert service.segment(RETAIL) == BUILTIN[RETAIL]
    assert service.approved_segments() == []
    Service(service.paths, token=TOKEN, port=PORT)  # a second start adds nothing
    assert len(service.store.all("SELECT * FROM segments")) == len(BUILTIN)
    assert service.approve_segment(session, RETAIL) == 1
    assert [t.segment_id for t in service.approved_segments()] == [RETAIL]
    approved = service.store.one("SELECT * FROM segments WHERE segment_id = ?", RETAIL)
    assert approved["state"] == "approved" and approved["approved_by"] and approved["approved_at"]
    assert [e["event"] for e in service.audit(f"segment:{RETAIL}")] == ["segment_approved"]
    with pytest.raises(NotAllowed, match="already approved"):
        service.approve_segment(session, RETAIL)


def test_an_untouched_builtin_draft_is_refreshed_on_start_and_anything_else_is_left(svc):
    service, _session = svc
    stale = {**BUILTIN[BUSINESS].to_dict(), "industries": ["hardware store", "restaurant", "dental office"]}
    service.store.run("UPDATE segments SET template = ?, sha256 = ? WHERE segment_id = ?",
                      json.dumps(stale), "stale", BUSINESS)
    service.store.run("UPDATE segments SET template = ?, sha256 = ? WHERE segment_id = ?",
                      json.dumps({**BUILTIN[RETAIL].to_dict(), "name": "Edited"}), "edited", RETAIL)
    service.store.run("UPDATE segments SET state = 'approved' WHERE segment_id = ?", RETAIL)
    restarted = Service(service.paths, token=TOKEN, port=PORT)
    assert restarted.segment(BUSINESS) == BUILTIN[BUSINESS]  # the untouched draft now holds NAICS titles
    kept = restarted.store.one("SELECT * FROM segments WHERE segment_id = ?", RETAIL)
    assert kept["sha256"] == "edited" and json.loads(kept["template"])["name"] == "Edited"
    assert len(restarted.store.all("SELECT * FROM segments")) == len(BUILTIN)


def test_saving_needs_a_session_and_a_valid_template(svc):
    service, session = svc
    template = dataclasses.replace(BUILTIN[BUSINESS], name="Corner shops")
    with pytest.raises(NotAllowed):
        service.save_draft(None, template)
    with pytest.raises(NotAllowed):
        service.adjust_segment(None, BUSINESS, "rent", Range(1000, 2000))
    bad = dict(template.settings)
    bad["rent"] = Range(5000, 1000)
    with pytest.raises(AppError, match="low value .* is above the high value"):
        service.save_draft(session, dataclasses.replace(template, settings=bad))
    # Malformed adjustments (Review Focus 3): plain refusals, no new version.
    for key, value, words in [
        ("rent", Range(5000, 1000), "above the high value"),
        ("cash_share_of_receipts", Range(-0.1, 0.1), "cannot be negative"),
        ("cash_share_of_receipts", Range(0.6, 0.9), "more than 100% of receipts"),
        ("foreign_countries", ["XX"], "not a country code"),
        ("no_such_setting", Range(1, 2), "no setting"),
    ]:
        with pytest.raises(AppError, match=words):
            service.adjust_segment(session, BUSINESS, key, value)
    assert [r["version"] for r in service.store.all("SELECT version FROM segments WHERE segment_id = ?",
                                                     BUSINESS)] == [1]
    assert service.save_draft(session, template) == 2
    assert service.segment(BUSINESS).name == "Corner shops" and service.segment(BUSINESS).version == 2
    assert [e["event"] for e in service.audit(f"segment:{BUSINESS}")] == ["segment_saved"]
    with pytest.raises(AppError, match="segment id"):
        service.save_draft(session, dataclasses.replace(template, segment_id="Bad Id!"))


def test_versions_are_frozen_and_adjusting_makes_a_new_version(svc):
    service, session = svc
    service.approve_segment(session, RETAIL)
    v1 = service.segment(RETAIL, 1)
    assert service.adjust_segment(session, RETAIL, "housing_payment", {"low": 700, "high": 1500}) == 2
    assert service.segment(RETAIL, 1) == v1 and service.segment(RETAIL, 1).sha256() == v1.sha256()
    v2 = service.segment(RETAIL)
    assert v2.version == 2 and v2.settings["housing_payment"] == Range(700, 1500)
    states = {r["version"]: r["state"] for r in service.store.all(
        "SELECT version, state FROM segments WHERE segment_id = ?", RETAIL)}
    assert states == {1: "approved", 2: "draft"}
    assert [t.version for t in service.approved_segments()] == [1]  # the draft isn't used until approved
    service.approve_segment(session, RETAIL)
    states = {r["version"]: r["state"] for r in service.store.all(
        "SELECT version, state FROM segments WHERE segment_id = ?", RETAIL)}
    assert states == {1: "retired", 2: "approved"}
    assert [t.version for t in service.approved_segments()] == [2]
    with pytest.raises(NotAllowed, match="Nothing changed"):
        service.save_draft(session, service.segment(RETAIL))


# ------------------------------------------------------------------ checks and the run gate
def test_approval_submits_one_check_and_a_clash_blocks_the_pairing(svc, fake_checks):
    service, session = svc
    approve_directly(service, STRUCT)
    fake_checks.clashes = [Clash(STRUCT, (RETAIL,), "fires_on_ordinary",
                                 "Ordinary customers in Retail salaried trigger the rf_cash_structuring detector.")]
    service.approve_segment(session, RETAIL)
    assert len(_check_jobs(service)) == 1
    service.approve_segment(session, BUSINESS)
    assert len(_check_jobs(service)) == 2
    jobs.run_pending(service)
    # Every approved detector against every approved template, alone and mixed.
    assert fake_checks.calls[-1] == ([STRUCT], [(RETAIL, 1), (BUSINESS, 1)])
    with pytest.raises(NotAllowed, match="Ordinary customers in Retail salaried trigger"):
        _start(service, session)
    _nothing_created(service)
    assert any("Ordinary customers in Retail salaried trigger" in line
               for line in service.segment_clashes([STRUCT], [RETAIL]))
    assert service.segment_clashes([STRUCT], [BUSINESS]) == []
    run_id = _start(service, session, segment_ids=[BUSINESS])
    assert service.run(run_id)["spec"]["segments"] == [
        {"segment_id": BUSINESS, "version": 1, "sha256": BUILTIN[BUSINESS].sha256()}]


def test_approving_a_card_checks_it_against_approved_segments(svc, fake_checks, monkeypatch):
    service, session = svc
    monkeypatch.setattr(Service, "approval_blockers", lambda self, card_id: [])  # Behavior is tested elsewhere
    service.approve_segment(session, RETAIL)
    jobs.run_pending(service)
    approve_directly(service, STRUCT)
    service.store.run("UPDATE cards SET state = 'behavior_review' WHERE id = ?", STRUCT)
    before = len(_check_jobs(service))
    service.approve(session, STRUCT)
    assert len(_check_jobs(service)) == before + 1
    jobs.run_pending(service)
    assert fake_checks.calls[-1] == ([STRUCT], [(RETAIL, 1)])
    _start(service, session)


def test_a_card_leaving_approval_queues_a_check(svc, fake_checks):
    service, session = svc
    _ready(service, session, RETAIL, flags=(STRUCT, FUNNEL))
    assert fake_checks.calls[-1][0] == [STRUCT, FUNNEL]
    before = len(_check_jobs(service))
    service.edit_param(session, FUNNEL, "c2.min_states", 3)  # sent back: no longer approved
    assert service.card_state(FUNNEL) == "meaning_approved"
    assert len(_check_jobs(service)) == before + 1
    jobs.run_pending(service)
    assert fake_checks.calls[-1] == ([STRUCT], [(RETAIL, 1)])
    _start(service, session)


def test_a_pending_check_blocks_the_run(svc):
    service, session = svc
    approve_directly(service, STRUCT)
    service.approve_segment(session, RETAIL)
    with pytest.raises(NotAllowed, match="still checking"):
        _start(service, session)
    _nothing_created(service)
    jobs.run_pending(service)
    _start(service, session)


def test_a_missing_check_blocks_the_run(svc):
    service, session = svc
    _ready(service, session, RETAIL)
    service.store.run("DELETE FROM segment_checks")
    jobs_before = len(_check_jobs(service))
    with pytest.raises(NotAllowed, match="haven't been checked"):
        _start(service, session)
    _nothing_created(service)
    assert len(_check_jobs(service)) == jobs_before + 1  # the missing check was started
    jobs.run_pending(service)
    _start(service, session)


def test_a_failed_check_blocks_the_run_and_is_started_again(svc, monkeypatch):
    service, session = svc
    approve_directly(service, STRUCT)

    def broken(*args, **kwargs):
        raise RuntimeError("the sandbox is not available")

    monkeypatch.setattr(checks, "check_segments", broken)
    service.approve_segment(session, RETAIL)
    jobs.run_pending(service)
    [row] = service.store.all("SELECT * FROM segment_checks")
    assert row["result"] == "failed" and "sandbox is not available" in json.loads(row["detail"])["error"]
    before = len(_check_jobs(service))
    with pytest.raises(NotAllowed, match="didn't finish.*still checking") as caught:
        _start(service, session)
    assert "RuntimeError" not in str(caught.value) and "sandbox" not in str(caught.value)
    _nothing_created(service)
    queued = _check_jobs(service)
    assert len(queued) == before + 1 and queued[-1]["state"] == "queued"  # started again


def test_an_unselected_clashing_card_blocks_the_run(svc, fake_checks):
    service, session = svc
    fake_checks.clashes = [Clash(FUNNEL, (RETAIL,), "fires_on_ordinary",
                                 "Ordinary customers in Retail salaried trigger the rf_funnel_account detector.")]
    _ready(service, session, RETAIL, flags=(STRUCT, FUNNEL))
    with pytest.raises(NotAllowed, match="trigger the Funnel account detector"):
        _start(service, session, flag_ids=[STRUCT])  # the final check would fail on it
    _nothing_created(service)


@pytest.mark.parametrize("kind", ["cites_ordinary", "replay_failed", "positive_silent"])
def test_a_replay_clash_blocks_only_runs_that_plant_that_card(svc, fake_checks, kind):
    service, session = svc
    fake_checks.clashes = [Clash(FUNNEL, (RETAIL,), kind,
                                 "Replaying the rf_funnel_account positive example, the detector also cited 2 "
                                 "ordinary transactions.")]
    _ready(service, session, RETAIL, flags=(STRUCT, FUNNEL))
    with pytest.raises(NotAllowed, match="also cited 2 ordinary transactions"):
        _start(service, session, flag_ids=[FUNNEL])
    _nothing_created(service)
    assert _start(service, session, flag_ids=[STRUCT])  # not planted, so not refused


def test_a_detector_error_blocks_every_run_on_its_segment(svc, fake_checks):
    service, session = svc
    fake_checks.clashes = [Clash(FUNNEL, (RETAIL,), "detector_error",
                                 "The rf_funnel_account detector raised an error.")]
    _ready(service, session, RETAIL, flags=(STRUCT, FUNNEL))
    with pytest.raises(NotAllowed, match="Funnel account detector raised an error"):
        _start(service, session, flag_ids=[STRUCT])


def test_a_mixed_clash_blocks_every_run_on_its_segments(svc, fake_checks):
    service, session = svc
    fake_checks.clashes = [Clash(STRUCT, (RETAIL, BUSINESS), "fires_on_ordinary",
                                 "Ordinary customers in Retail salaried and Small business mixed trigger it.")]
    _ready(service, session, RETAIL, BUSINESS)
    for chosen in ([RETAIL, BUSINESS], [RETAIL], [BUSINESS]):
        with pytest.raises(NotAllowed, match="mixed trigger it"):
            _start(service, session, segment_ids=chosen)
    _nothing_created(service)


def _corner_shop() -> SegmentTemplate:
    data = BUILTIN[BUSINESS].to_dict()
    data.update(segment_id="corner_shop", name="Corner shop", industries=["Grocery and Convenience Retailers"])
    return SegmentTemplate.from_dict(data)


def test_a_choice_of_two_of_three_segments_uses_the_all_approved_check(svc, fake_checks):
    service, session = svc
    corner = "corner_shop"
    fake_checks.clashes = [Clash(STRUCT, (corner,), "fires_on_ordinary",
                                 "Ordinary customers in Corner shop trigger the rf_cash_structuring detector.")]
    approve_directly(service, STRUCT)
    service.save_draft(session, _corner_shop())
    for segment_id in (RETAIL, BUSINESS, corner):
        service.approve_segment(session, segment_id)
    jobs.run_pending(service)
    # Every check covers all three approved segments; none runs over the chosen two.
    every = [(corner, 1), (RETAIL, 1), (BUSINESS, 1)]
    assert [len(templates) for _, templates in fake_checks.calls] == [1, 2, 3]  # all approved at each approval
    assert fake_checks.calls[-1][1] == every
    calls = len(fake_checks.calls)
    run_id = _start(service, session, segment_ids=[RETAIL, BUSINESS])  # Corner shop's own clash doesn't block
    assert len(fake_checks.calls) == calls and len(_check_jobs(service)) == 3
    assert [s["segment_id"] for s in service.run(run_id)["spec"]["segments"]] == [RETAIL, BUSINESS]
    service.store.run("UPDATE jobs SET state = 'done' WHERE kind = 'stage_b'")
    with pytest.raises(NotAllowed, match="Ordinary customers in Corner shop trigger the Cash structuring detector"):
        _start(service, session, segment_ids=[corner, RETAIL])
    # A clash in the all-approved mix blocks the two-segment run too.
    fake_checks.clashes = [Clash(STRUCT, (BUSINESS, corner, RETAIL), "fires_on_ordinary",
                                 "Ordinary customers in all three mixed trigger it.")]
    service.store.run("DELETE FROM segment_checks")
    with pytest.raises(NotAllowed, match="still checking"):
        _start(service, session, segment_ids=[RETAIL, BUSINESS])
    jobs.run_pending(service)
    assert fake_checks.calls[-1][1] == every
    with pytest.raises(NotAllowed, match="all three mixed trigger it"):
        _start(service, session, segment_ids=[RETAIL, BUSINESS])
    assert service.segment_clashes(None, [RETAIL]) == ["Ordinary customers in all three mixed trigger it."]


def test_a_run_needs_approved_segments(svc):
    service, session = svc
    _ready(service, session, RETAIL)
    with pytest.raises(AppError, match="Choose at least one customer segment"):
        _start(service, session, segment_ids=[])
    with pytest.raises(NotAllowed, match="Small business isn't approved"):
        _start(service, session, segment_ids=[BUSINESS])
    with pytest.raises(NotAllowed, match="no customer segment"):
        _start(service, session, segment_ids=["no_such_segment"])
    _nothing_created(service)


# ------------------------------------------------------------------ widening (R92a, the middle path)
def test_a_missing_activity_offers_widening(svc):
    service, session = svc
    _ready(service, session, RETAIL, flags=(FOREIGN,))
    with pytest.raises(NeedsWidening) as caught:
        _start(service, session, flag_ids=[FOREIGN])
    (offer,) = caught.value.offers
    assert offer.segment_id == RETAIL and offer.flag_id == FOREIGN
    assert set(offer.missing) == {"WIRE_OUT", "FOREIGN"}
    assert offer.message.startswith("Retail salaried customers have no ")
    assert "payments to or from other countries" in offer.message and offer.message.endswith("?")
    assert SETTINGS["foreign_wires_per_year"].label in offer.message
    for internal in ("foreign_wires_per_year", "WIRE_OUT", "FOREIGN", FOREIGN, "c1", "c2"):
        assert internal not in offer.message
    _nothing_created(service)


def test_yes_makes_a_draft_version_that_needs_approval(svc):
    service, session = svc
    _ready(service, session, RETAIL, flags=(FOREIGN,))
    job_id = service.widen_segment(session, RETAIL, FOREIGN)
    job = service.job(job_id)
    assert job["kind"] == "segment_draft" and job["state"] == "queued"
    assert job["payload"]["segment_id"] == RETAIL and job["payload"]["base_version"] == 1
    assert set(job["payload"]["planned_kinds"]) >= {"WIRE_OUT", "FOREIGN"}
    assert FOREIGN not in json.dumps(job["payload"])  # the author gets activity kinds only
    with pytest.raises(NotAllowed, match="already being drafted"):
        service.widen_segment(session, RETAIL, FOREIGN)
    with pytest.raises(NeedsWidening):
        _start(service, session, flag_ids=[FOREIGN])
    # The author's result (Task 7) lands as a new draft version.
    assert service.save_draft(session, _widened(service.segment(RETAIL))) == 2
    with pytest.raises(NeedsWidening):
        _start(service, session, flag_ids=[FOREIGN])
    service.approve_segment(session, RETAIL)
    with pytest.raises(NotAllowed, match="still checking"):
        _start(service, session, flag_ids=[FOREIGN])
    jobs.run_pending(service)
    assert service.job(job_id)["state"] == "failed"  # no segment author yet (Task 7)
    run_id = _start(service, session, flag_ids=[FOREIGN])
    assert service.run(run_id)["spec"]["segments"][0]["version"] == 2
    with pytest.raises(AppError, match="already has"):
        service.widen_segment(session, RETAIL, FOREIGN)


def test_no_leaves_the_flag_out_of_that_segment(svc, fake_checks):
    from stage_b.test_segment_runs import segment_planner

    from redflag_sim.stage_b.allocate import AllocationError

    service, session = svc
    _ready(service, session, RETAIL, BUSINESS)
    planned = []

    def recording(spec, approved, institution, work_dir, **kwargs):
        planned.append(segment_planner(spec, approved, institution, work_dir, **kwargs))
        raise AllocationError("stopped after planning (test)")

    service._stage_b_overrides["planner"] = recording
    run_id = _start(service, session, segment_ids=[RETAIL, BUSINESS], n_episodes=4,
                    left_out={STRUCT: [BUSINESS]})
    assert service.run(run_id)["left_out"] == {STRUCT: [BUSINESS]}
    jobs.run_pending(service)
    (allocation,) = planned
    assert allocation.slots and {s.segment_id for s in allocation.slots} == {RETAIL}
    service.store.run("UPDATE jobs SET state = 'done' WHERE kind = 'stage_b'")
    with pytest.raises(NotAllowed, match="fits none of this run's segments.*leave it out"):
        _start(service, session, segment_ids=[RETAIL, BUSINESS], left_out={STRUCT: [RETAIL, BUSINESS]})
    with pytest.raises(AppError, match="isn't in this run"):
        _start(service, session, segment_ids=[RETAIL], left_out={STRUCT: [BUSINESS]})
    with pytest.raises(AppError, match="Funnel account isn't in this run") as caught:
        _start(service, session, segment_ids=[RETAIL], left_out={FUNNEL: [RETAIL]})
    assert FUNNEL not in str(caught.value)


def test_a_no_answers_the_widening_offer(svc):
    service, session = svc
    _ready(service, session, RETAIL, BUSINESS, flags=(STRUCT, FOREIGN))
    with pytest.raises(NeedsWidening) as caught:
        _start(service, session, flag_ids=[STRUCT, FOREIGN], segment_ids=[RETAIL, BUSINESS])
    assert {(o.flag_id, o.segment_id) for o in caught.value.offers} == {(FOREIGN, RETAIL), (FOREIGN, BUSINESS)}
    with pytest.raises(NotAllowed, match="fits none"):
        _start(service, session, flag_ids=[STRUCT, FOREIGN], segment_ids=[RETAIL, BUSINESS],
               left_out={FOREIGN: [RETAIL, BUSINESS]})


def test_an_app_home_from_before_segments_opens_with_empty_left_out(tmp_path):
    import sqlite3

    paths = AppPaths(tmp_path / "home")
    paths.db.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(paths.db) as con:  # the runs table as it was before customer segments
        con.execute("CREATE TABLE runs (run_id TEXT PRIMARY KEY, spec TEXT NOT NULL, run_dir TEXT NOT NULL, "
                    "job_id INTEGER, status TEXT NOT NULL, summary TEXT NOT NULL DEFAULT '{}', "
                    "created TEXT NOT NULL, finished TEXT)")
        con.execute("INSERT INTO runs(run_id, spec, run_dir, status, created) VALUES (?, ?, ?, 'short', ?)",
                    ("run_old", json.dumps({"run_id": "run_old", "flag_ids": [STRUCT]}), str(tmp_path / "r"), now()))
    service = Service(paths, token=TOKEN, port=PORT)
    with sqlite3.connect(paths.db) as con:
        assert "left_out" in {r[1] for r in con.execute("PRAGMA table_info(runs)")}
    row = service.run("run_old")
    assert row["left_out"] == {} and row["status"] == "short"
    assert [r["run_id"] for r in service.runs()] == ["run_old"]
    assert {r["segment_id"] for r in service.segments()} == set(BUILTIN)  # the built-ins are added on open


# ------------------------------------------------------------------ pinned versions on resume
def _stopping_run_stage_b(monkeypatch, seen):
    from redflag_sim.stage_b import pipeline

    def fake(spec, approved, author, run_dir, **kwargs):
        seen.append(([(t.segment_id, t.version) for t in kwargs.get("segments", ())], kwargs.get("left_out")))
        run_dir.mkdir(parents=True, exist_ok=True)  # the real pipeline pins the spec before any model call
        (run_dir / "spec.json").write_text(json.dumps(spec.to_dict()))
        raise BackendError("the model provider is not reachable")

    monkeypatch.setattr(pipeline, "run_stage_b", fake)


def test_resume_uses_v1_after_v2_is_approved(svc, monkeypatch):
    service, session = svc
    _ready(service, session, RETAIL)
    seen = []
    _stopping_run_stage_b(monkeypatch, seen)
    run_id = _start(service, session)
    jobs.run_pending(service)
    assert service.run(run_id)["status"] == "stopped"
    service.adjust_segment(session, RETAIL, "housing_payment", {"low": 700, "high": 1500})
    service.approve_segment(session, RETAIL)
    service.resume_run(session, run_id)
    jobs.run_pending(service)
    assert seen == [([(RETAIL, 1)], {}), ([(RETAIL, 1)], {})]


def test_widening_never_changes_an_earlier_run(svc, monkeypatch):
    service, session = svc
    _ready(service, session, RETAIL, flags=(STRUCT, FOREIGN))
    seen = []
    _stopping_run_stage_b(monkeypatch, seen)
    earlier = _start(service, session)
    jobs.run_pending(service)
    service.widen_segment(session, RETAIL, FOREIGN)
    service.save_draft(session, _widened(service.segment(RETAIL)))
    service.approve_segment(session, RETAIL)
    jobs.run_pending(service)
    service.resume_run(session, earlier)
    jobs.run_pending(service)
    later = _start(service, session, flag_ids=[FOREIGN])
    jobs.run_pending(service)
    assert [s for s, _ in seen] == [[(RETAIL, 1)], [(RETAIL, 1)], [(RETAIL, 2)]]
    assert service.run(earlier)["spec"]["segments"][0]["version"] == 1
    assert service.run(later)["spec"]["segments"][0]["version"] == 2


def test_a_pinned_template_that_changed_is_refused(svc, monkeypatch):
    service, session = svc
    _ready(service, session, RETAIL)
    seen = []
    _stopping_run_stage_b(monkeypatch, seen)
    run_id = _start(service, session)
    jobs.run_pending(service)
    service.store.run("UPDATE segments SET sha256 = ? WHERE segment_id = ? AND version = 1", "0" * 64, RETAIL)
    service.resume_run(session, run_id)
    jobs.run_pending(service)
    assert "changed" in service.run(run_id)["message"]


# ------------------------------------------------------------------ institution
def _without(*codes) -> Profile:
    data = Profile.default().to_dict()
    data["offered"] = [c for c in data["offered"] if c not in codes]
    return Profile.from_dict(data)


def test_an_institution_change_flags_templates_it_breaks(svc, fake_checks):
    service, session = svc
    _ready(service, session, RETAIL, BUSINESS)
    checks_before = len(_check_jobs(service))
    service.save_institution(session, _without("CHECK_DEPOSIT"))  # businesses can't bank their checks
    states = {r["segment_id"]: r["state"] for r in service.store.all("SELECT segment_id, state FROM segments")}
    assert states == {RETAIL: "approved", BUSINESS: "needs_review"}
    [event] = [e for e in service.audit(f"segment:{BUSINESS}") if e["event"] == "segment_needs_review"]
    assert any(SETTINGS["check_share_of_receipts"].label in p for p in event["record"]["problems"])
    assert [t.segment_id for t in service.approved_segments()] == [RETAIL]
    assert len(_check_jobs(service)) == checks_before + 1  # the rest are checked under the new profile
    jobs.run_pending(service)
    assert fake_checks.calls[-1][1] == [(RETAIL, 1)]
    with pytest.raises(NotAllowed, match="Small business needs review"):
        _start(service, session, segment_ids=[BUSINESS])
    with pytest.raises(NotAllowed, match="does not offer"):
        service.approve_segment(session, BUSINESS)
    _start(service, session, segment_ids=[RETAIL])


def test_a_segment_needing_review_is_approved_again_once_the_institution_change_is_undone(svc, fake_checks):
    service, session = svc
    _ready(service, session, BUSINESS)
    before = service.institution()
    service.save_institution(session, _without("CHECK_DEPOSIT"))
    assert {r["segment_id"]: r["state"] for r in service.segments()}[BUSINESS] == "needs_review"
    service.save_institution(session, before)  # undone: the template fits again
    checks_before = len(_check_jobs(service))
    assert service.approve_segment(session, BUSINESS) == 1
    assert [(t.segment_id, t.version) for t in service.approved_segments()] == [(BUSINESS, 1)]
    event = [e for e in service.audit(f"segment:{BUSINESS}") if e["event"] == "segment_approved"][-1]
    assert event["record"]["note"]
    assert len(_check_jobs(service)) == checks_before + 1
    jobs.run_pending(service)
    assert _start(service, session, segment_ids=[BUSINESS])


def test_widening_is_refused_while_a_newer_draft_waits(svc):
    service, session = svc
    _ready(service, session, RETAIL, flags=(STRUCT, FOREIGN))
    service.adjust_segment(session, RETAIL, "housing_payment", {"low": 700, "high": 1500})
    with pytest.raises(NotAllowed, match="Approve version 2 of Retail salaried first"):
        service.widen_segment(session, RETAIL, FOREIGN)
    assert service.store.all("SELECT id FROM jobs WHERE kind = 'segment_draft'") == []
    service.approve_segment(session, RETAIL)
    assert service.widen_segment(session, RETAIL, FOREIGN)


def test_a_replay_clash_on_a_segment_the_card_is_left_out_of_does_not_block(svc, fake_checks):
    service, session = svc
    fake_checks.clashes = [
        Clash(STRUCT, (BUSINESS,), "cites_ordinary", "Replaying it, the detector also cited 2 ordinary transactions."),
    ]
    _ready(service, session, RETAIL, BUSINESS)
    with pytest.raises(NotAllowed, match="also cited 2 ordinary transactions"):
        _start(service, session, segment_ids=[RETAIL, BUSINESS])
    assert _start(service, session, segment_ids=[RETAIL, BUSINESS], left_out={STRUCT: [BUSINESS]})


def test_a_population_clash_blocks_even_when_the_card_is_left_out(svc, fake_checks):
    service, session = svc
    fake_checks.clashes = [Clash(STRUCT, (BUSINESS,), "fires_on_ordinary", "Ordinary small businesses trigger it.")]
    _ready(service, session, RETAIL, BUSINESS)
    with pytest.raises(NotAllowed, match="Ordinary small businesses trigger it"):
        _start(service, session, segment_ids=[RETAIL, BUSINESS], left_out={STRUCT: [BUSINESS]})


def test_institution_about_does_not_change_the_profile_hash(svc):
    service, session = svc
    profile = service.institution()
    version = service.store.setting("institution_version", 0)
    assert service.institution_about() == {"revision": 0, "kind": None, "lines": []}
    with pytest.raises(NotAllowed):
        service.save_institution_about(None, "community", ["retail"])
    with pytest.raises(AppError, match="community, regional or large"):
        service.save_institution_about(session, "huge", ["retail"])
    assert service.save_institution_about(session, "community", [" retail ", "", "small business"]) == 1
    assert service.save_institution_about(session, "regional", ["retail"]) == 2
    assert service.institution_about() == {"revision": 2, "kind": "regional", "lines": ["retail"]}
    assert service.institution().sha256() == profile.sha256()
    assert service.store.setting("institution_version", 0) == version
    assert [e["event"] for e in service.audit("institution")][-2:] == ["institution_about_saved"] * 2
    service.save_draft(session, dataclasses.replace(BUILTIN[RETAIL], name="Salaried staff"))
    row = service.store.one("SELECT about_revision FROM segments WHERE segment_id = ? AND version = 2", RETAIL)
    assert row["about_revision"] == 2


# ------------------------------------------------------------------ preview
def test_the_preview_makes_no_model_calls(svc):
    service, _ = svc
    preview = service.segment_preview(BUSINESS, seed=3)
    assert CountingAuthor.calls == []
    assert preview.summary and any(SETTINGS["monthly_revenue"].label in line for line in preview.summary)
    assert not any(key in " ".join(preview.summary) for key in SETTINGS if "_" in key)
    assert preview.month and {"date", "activity", "direction", "amount"} <= set(preview.month[0])
    assert len(preview.year) == 12 and all(total >= 0 for _, total in preview.year)
    assert service.segment_preview(BUSINESS, seed=3) == preview  # same seed, same customer
    assert service.segment_preview(BUSINESS, seed=4) != preview


# ------------------------------------------------------------------ CLI
def test_the_cli_applies_the_same_check_gate(tmp_path, monkeypatch, fake_checks, capsys):
    from redflag_sim import cli
    from redflag_sim.app.store import HOME_ENV
    from redflag_sim.stage_a import backends
    from redflag_sim.stage_b import pipeline
    from redflag_sim.stage_b.pipeline import RunResult

    home = tmp_path / "home"
    monkeypatch.setenv(HOME_ENV, str(home))
    monkeypatch.setenv("HOME", str(tmp_path))
    service = Service(AppPaths(home), token=TOKEN, port=PORT)
    service.store.set_setting("institution_confirmed", True)
    session = service.open_session(TOKEN, HEADERS)
    approve_directly(service, STRUCT)
    service.approve_segment(session, RETAIL)  # its check is queued, not run
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"run_id": "run_cli_seg", "flag_ids": [STRUCT], "n_episodes": 2,
                                "period_start": START.isoformat(), "period_end": END.isoformat(), "seed": 3}))

    class Fake:
        label, spec = "fake", "fake:model"

    monkeypatch.setattr(backends, "make_backend", lambda *a, **k: Fake())
    seen = []

    def fake_run(spec, approved, author, run_dir, **kwargs):
        seen.append([(t.segment_id, t.version) for t in kwargs.get("segments", ())])
        run_dir.mkdir(parents=True, exist_ok=True)
        return RunResult(run_dir, "short", ())

    monkeypatch.setattr(pipeline, "run_stage_b", fake_run)
    assert cli.main(["run", str(spec), "--segments", RETAIL]) == 2
    assert "still checking" in capsys.readouterr().out and seen == []
    assert cli.main(["run", str(spec), "--segments", f"{RETAIL},{BUSINESS}"]) == 2
    assert "Small business isn't approved" in capsys.readouterr().out
    jobs.run_pending(service)
    assert cli.main(["run", str(spec), "--segments", RETAIL]) == 0
    assert seen == [[(RETAIL, 1)]]
    assert service.run("run_cli_seg")["left_out"] == {}
    # Resuming a pinned run: other --leave-out choices are refused, not ignored.
    run_dir = Path(service.run("run_cli_seg")["run_dir"])
    (run_dir / "segments.json").write_text("[]")
    (run_dir / "left_out.json").write_text("{}")
    pinned = json.loads(spec.read_text()) | {"segments": [{"segment_id": RETAIL, "version": 1,
                                                           "sha256": BUILTIN[RETAIL].sha256()}]}
    spec.write_text(json.dumps(pinned))
    assert cli.main(["run", str(spec), "--leave-out", f"{STRUCT}={RETAIL}"]) == 2
    assert "other --leave-out choices" in capsys.readouterr().out
    assert cli.main(["run", str(spec)]) == 0
    assert seen[-1] == [(RETAIL, 1)]


def test_a_cli_segment_run_is_recorded_with_its_segments_and_resumes_in_the_app(tmp_path, monkeypatch,
                                                                               fake_checks):
    from redflag_sim import cli
    from redflag_sim.app.store import HOME_ENV
    from redflag_sim.stage_a import backends
    from redflag_sim.stage_b import pipeline

    home = tmp_path / "home"
    monkeypatch.setenv(HOME_ENV, str(home))
    monkeypatch.setenv("HOME", str(tmp_path))
    service = Service(AppPaths(home), token=TOKEN, port=PORT, author_factory=_factory)
    service.store.set_setting("institution_confirmed", True)
    session = service.open_session(TOKEN, HEADERS)
    approve_directly(service, STRUCT)
    service.approve_segment(session, RETAIL)
    jobs.run_pending(service)
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"run_id": "run_cli_res", "flag_ids": [STRUCT], "n_episodes": 2,
                                "period_start": START.isoformat(), "period_end": END.isoformat(), "seed": 3}))

    class Fake:
        label, spec = "fake", "fake:model"

    monkeypatch.setattr(backends, "make_backend", lambda *a, **k: Fake())
    seen = []

    def fake_run(spec, approved, author, run_dir, **kwargs):
        seen.append(([r.segment_id for r in spec.segments],
                     [(t.segment_id, t.version) for t in kwargs.get("segments", ())]))
        raise BackendError("the model provider is not reachable")

    monkeypatch.setattr(pipeline, "run_stage_b", fake_run)
    assert cli.main(["run", str(spec), "--segments", RETAIL]) == 1
    row = service.run("run_cli_res")
    assert row["status"] == "stopped"
    assert [(s["segment_id"], s["version"]) for s in row["spec"]["segments"]] == [(RETAIL, 1)]
    assert seen[0][0] == [RETAIL]  # the pipeline gets the same spec the app recorded
    service.resume_run(session, "run_cli_res")
    jobs.run_pending(service)
    assert seen[-1] == ([RETAIL], [(RETAIL, 1)]) and len(seen) == 2


# ------------------------------------------------------------------ a real run (sandboxed builds)
@needs_os_sandbox
def test_a_run_pins_its_segments_and_the_bundle_names_them(tmp_path, fake_checks):
    from stage_b.test_segment_runs import ProfiledAuthor, segment_planner

    service = Service(AppPaths(tmp_path / "home"), token=TOKEN, port=PORT, author_factory=ProfiledAuthor,
                      stage_b_overrides={"planner": segment_planner})
    service.store.set_setting("institution_confirmed", True)
    session = service.open_session(TOKEN, HEADERS)
    _ready(service, session, RETAIL, BUSINESS)
    run_id = _start(service, session, segment_ids=[RETAIL, BUSINESS])
    jobs.run_pending(service)
    row = service.run(run_id)
    assert row["status"] == "complete", row
    run_dir = Path(row["run_dir"])
    pinned = json.loads((run_dir / "segments.json").read_text())
    assert [(p["segment_id"], p["version"]) for p in pinned] == [(RETAIL, 1), (BUSINESS, 1)]
    manifest = json.loads((run_dir / "bundle" / "manifest.json").read_text())
    assert [s["segment_id"] for s in manifest["segments"]] == [RETAIL, BUSINESS]
    report = service.run_report(run_id)
    assert "Retail salaried (retail_salaried), version 1" in report
    assert "Small business (small_business), version 1" in report


# ------------------------------------------------------------------ the gate binds the queued run (Codex I1)
def test_a_card_approved_while_the_run_is_queued_stops_it_before_it_starts(svc, fake_checks, monkeypatch):
    service, session = svc
    _ready(service, session, RETAIL)
    seen = []
    _stopping_run_stage_b(monkeypatch, seen)
    run_id = _start(service, session)
    # Approved while the run waits: its detector never passed the check with this run's segments.
    fake_checks.clashes = [Clash(FUNNEL, (RETAIL,), "fires_on_ordinary", "Ordinary customers trip it.")]
    approve_directly(service, FUNNEL)
    jobs.run_pending(service)
    assert seen == []  # the pipeline never started
    row = service.run(run_id)
    assert row["status"] == "failed"
    assert "changed after this run was queued" in row["message"] and "Start a new run" in row["message"]
    assert row["summary"]["resumable"] is False
    with pytest.raises(NotAllowed, match="can't fix"):
        service.resume_run(session, run_id)


def test_an_institution_changed_while_the_run_is_queued_stops_it_before_it_starts(svc, monkeypatch):
    from redflag_sim.world.institution import save_profile

    service, session = svc
    _ready(service, session, RETAIL)
    seen = []
    _stopping_run_stage_b(monkeypatch, seen)
    run_id = _start(service, session)
    # The app refuses a save while a job waits; the file can still change under it.
    with pytest.raises(NotAllowed, match="wait for it to finish"):
        service.save_institution(session, _without("WIRE_IN").with_version(2))
    save_profile(_without("WIRE_IN").with_version(2), service.paths.institution)
    jobs.run_pending(service)
    assert seen == []
    row = service.run(run_id)
    assert row["status"] == "failed" and "institution" in row["message"]


def test_a_run_queued_under_an_unchanged_combination_starts(svc, monkeypatch):
    service, session = svc
    _ready(service, session, RETAIL)
    seen = []
    _stopping_run_stage_b(monkeypatch, seen)
    run_id = _start(service, session)
    gate = json.loads(service.store.one("SELECT gate FROM runs WHERE run_id = ?", run_id)["gate"])
    key, _, _ = service._current_check()
    assert gate["check_key"] == key
    assert gate["institution"] == [service.institution().version, service.institution().sha256()]
    jobs.run_pending(service)
    assert seen == [([(RETAIL, 1)], {})]
    # A resume rests on the run's own pins (R88), not on today's combination.
    approve_directly(service, FUNNEL)
    service.resume_run(session, run_id)
    jobs.run_pending(service)
    assert len(seen) == 2


# ------------------------------------------------------------------ clash phase (Codex I6)
def test_a_replay_detector_error_blocks_only_runs_that_plant_that_card(svc, fake_checks):
    service, session = svc
    fake_checks.clashes = [Clash(FUNNEL, (RETAIL,), "detector_error",
                                 "The rf_funnel_account detector raised an error on its positive example.",
                                 phase="replay")]
    _ready(service, session, RETAIL, flags=(STRUCT, FUNNEL))
    with pytest.raises(NotAllowed, match="raised an error on its positive example"):
        _start(service, session, flag_ids=[FUNNEL])
    _nothing_created(service)
    assert _start(service, session, flag_ids=[STRUCT])


ACH = "rf_ach_inflows"


def _ach_card(service: Service) -> None:
    """An approved card that counts ACH credits: it fits Small business, not Retail salaried, and an
    individual's normal can't gain ACH credits (no widening offer)."""
    card = _simple_card(ACH, "ACH_CREDIT")
    target = service.paths.card_dir(ACH)
    target.mkdir(parents=True)
    dump_card(card, target)
    (target / "detector.sql").write_text("SELECT 1 WHERE FALSE\n")
    digest = sha256_file(target / "detector.sql")
    service.store.run(
        "INSERT INTO cards(id, state, version, triage, reason, stage_a_version, detector_sha256, approved_version,"
        " approved_sha256, created, updated) VALUES (?, 'approved', 1, 'transactions', 'test', 1, ?, 1, ?, ?, ?)",
        ACH, digest, digest, now(), now())


def test_a_replay_clash_on_a_segment_the_card_does_not_fit_does_not_block(svc, fake_checks):
    """The ACH card doesn't fit Retail salaried, so the allocator never plants it there: its replay
    clash there doesn't block a run that has Retail salaried only for other customers."""
    service, session = svc
    fake_checks.clashes = [Clash(ACH, (RETAIL,), "positive_silent",
                                 "The rf_ach_inflows detector stayed silent on its own positive example.")]
    _ach_card(service)
    _ready(service, session, RETAIL, BUSINESS)
    assert fake_checks.calls[-1][0] == [ACH, STRUCT]
    assert _start(service, session, flag_ids=[ACH], segment_ids=[RETAIL, BUSINESS])
    # Where it can be planted, the same kind of clash still blocks.
    fake_checks.clashes = [Clash(ACH, (BUSINESS,), "positive_silent",
                                 "The rf_ach_inflows detector stayed silent on its own positive example.")]
    service.store.run("DELETE FROM segment_checks")
    service.store.run("UPDATE runs SET status = 'failed'")
    service.store.run("UPDATE jobs SET state = 'failed' WHERE kind = 'stage_b'")
    service.queue_segment_checks()
    jobs.run_pending(service)
    with pytest.raises(NotAllowed, match="stayed silent on its own positive example"):
        _start(service, session, flag_ids=[ACH], segment_ids=[RETAIL, BUSINESS])


def test_a_population_clash_still_blocks_every_run_on_its_segments(svc, fake_checks):
    service, session = svc
    fake_checks.clashes = [Clash(FUNNEL, (BUSINESS,), "detector_error",
                                 "The rf_funnel_account detector raised an error on ordinary customers.",
                                 phase="population")]
    _ready(service, session, RETAIL, BUSINESS, flags=(STRUCT, FUNNEL))
    with pytest.raises(NotAllowed, match="raised an error on ordinary customers"):
        _start(service, session, flag_ids=[STRUCT], segment_ids=[RETAIL, BUSINESS])


def test_a_stored_clash_without_a_phase_counts_as_a_population_clash(svc, fake_checks):
    service, session = svc
    fake_checks.clashes = [Clash(FUNNEL, (RETAIL,), "cites_ordinary",
                                 "Replaying the rf_funnel_account positive example, it also cited 2 rows.")]
    _ready(service, session, RETAIL, flags=(STRUCT, FUNNEL))
    [row] = service.store.all("SELECT check_key, detail FROM segment_checks WHERE result = 'clashes'")
    detail = json.loads(row["detail"])
    assert [c["phase"] for c in detail["clashes"]] == ["replay"]
    for clash in detail["clashes"]:
        del clash["phase"]  # as an older check stored it
    service.store.run("UPDATE segment_checks SET detail = ? WHERE check_key = ?", json.dumps(detail),
                      row["check_key"])
    with pytest.raises(NotAllowed, match="also cited 2 rows"):
        _start(service, session, flag_ids=[STRUCT])
