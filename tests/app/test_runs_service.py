"""Stage B runs in the app: start guards, the job, stop and resume, downloads and the CLI's runs (offline).

The fixture author from the pipeline tests writes each slot's script; a fixed planner
stands in for the allocator, so nothing here calls a model.
"""

from __future__ import annotations

import io
import json
import shutil
import zipfile
from datetime import date
from pathlib import Path

import pytest
from stage_b.test_pipeline import FixtureAuthor, _single

from redflag_sim.app import jobs
from redflag_sim.app.evidence_pack import sha256_file
from redflag_sim.app.service import MAX_EPISODES, AppError, NotAllowed, Service
from redflag_sim.app.store import AppPaths, now
from redflag_sim.stage_a.backends import BackendError
from redflag_sim.stage_b import generator
from redflag_sim.stage_b.spec import Allocation

from .bundle_fakes import write_fake_bundle
from .conftest import HEADERS, PORT, REPO, TOKEN, needs_os_sandbox

FLAGS = ("rf_cash_structuring", "rf_funnel_account")
START, END = date(2024, 7, 1), date(2025, 6, 30)


def two_singles(spec, approved, institution, work_dir):
    return Allocation((_single(0, 3333), _single(1, 4444)))


def approve_directly(service: Service, flag: str) -> None:
    """Test setup only: an approved card row and files, as ``approve`` leaves them."""
    target = service.paths.card_dir(flag)
    shutil.copytree(REPO / "cards" / flag, target)
    from redflag_sim.cards import load_card

    version = load_card(target).version
    digest = sha256_file(target / "detector.sql")
    service.store.run(
        "INSERT INTO cards(id, state, version, triage, reason, stage_a_version, detector_sha256, approved_version,"
        " approved_sha256, created, updated) VALUES (?, 'approved', ?, 'transactions', 'test', ?, ?, ?, ?, ?, ?)",
        flag, version, version, digest, version, digest, now(), now())


def make_runs_service(home: Path, *, confirmed: bool = True, **overrides) -> Service:
    service = Service(AppPaths(home), token=TOKEN, port=PORT, author_factory=FixtureAuthor,
                      stage_b_overrides={"planner": two_singles, **overrides})
    if confirmed:
        service.store.set_setting("institution_confirmed", True)
    return service


@pytest.fixture(autouse=True)
def fixed_seed(monkeypatch):
    """The service draws each run's id and seed (the background seed derives from both); pin
    them so the sandboxed builds are reproducible. The real id is tested on its own."""
    from redflag_sim.app import service as service_module

    ids = iter(f"run_20261124T120000Z_{i:04x}" for i in range(100))
    monkeypatch.setattr(service_module, "new_run_id", lambda: next(ids))
    monkeypatch.setattr(service_module.secrets, "randbelow", lambda n: 77)


@pytest.fixture
def runs(tmp_path):
    service = make_runs_service(tmp_path / "home")
    for flag in FLAGS:
        approve_directly(service, flag)
    return service, service.open_session(TOKEN, HEADERS)


def _start(service, session, **overrides):
    values = {"flag_ids": [FLAGS[0]], "n_episodes": 2, "period_start": START, "period_end": END}
    values.update(overrides)
    return service.start_run(session, **values)


def _nothing_created(service):
    assert service.runs() == []
    assert service.store.all("SELECT id FROM jobs WHERE kind = 'stage_b'") == []


# ------------------------------------------------------------------ start guards
@pytest.mark.parametrize(("overrides", "message"), [
    ({"flag_ids": []}, "Choose at least one red flag"),
    ({"n_episodes": MAX_EPISODES + 1}, f"at most {MAX_EPISODES}"),
    ({"n_episodes": 0}, "at least 1"),
    ({"period_start": END, "period_end": START}, "ends before it starts"),
    ({"max_flags": 4}, "1 to 3"),
    ({"flag_ids": ["rf_unknown"]}, "can't be used"),
])
def test_a_bad_request_is_refused_and_creates_nothing(runs, overrides, message):
    service, session = runs
    with pytest.raises(AppError, match=message):
        _start(service, session, **overrides)
    _nothing_created(service)


def test_a_run_needs_a_session_and_a_confirmed_institution(tmp_path):
    service = make_runs_service(tmp_path / "home", confirmed=False)
    approve_directly(service, FLAGS[0])
    session = service.open_session(TOKEN, HEADERS)
    with pytest.raises(NotAllowed):
        _start(service, None)
    with pytest.raises(NotAllowed, match="institution"):
        _start(service, session)
    _nothing_created(service)


def test_a_card_whose_detector_changed_is_not_offered_and_is_refused(runs):
    service, session = runs
    assert [c.card_id for c in service.runnable_cards()] == list(FLAGS)
    detector = service.paths.card_dir(FLAGS[1]) / "detector.sql"
    detector.write_text(detector.read_text() + "\n-- edited\n")
    assert [c.card_id for c in service.runnable_cards()] == [FLAGS[0]]
    with pytest.raises(NotAllowed, match=FLAGS[1]):
        _start(service, session, flag_ids=list(FLAGS))
    _nothing_created(service)


def test_a_second_start_is_refused_while_the_first_is_queued(runs):
    service, session = runs
    first = _start(service, session)
    with pytest.raises(NotAllowed, match="already"):
        _start(service, session)
    assert [r["run_id"] for r in service.runs()] == [first]


def test_a_real_run_id_is_unique_and_says_nothing_about_the_flags():
    import re

    from redflag_sim.app.service import new_run_id

    first, second = new_run_id(), new_run_id()
    assert re.fullmatch(r"run_\d{8}T\d{6}Z_[0-9a-f]{4}", first) and first != second


def test_the_run_id_and_seed_are_drawn_and_say_nothing_about_the_flags(runs):
    service, session = runs
    run_id = _start(service, session)
    row = service.run(run_id)
    assert row["status"] == "queued" and run_id.startswith("run_")
    assert not any(part in run_id for flag in FLAGS for part in flag.split("_")[1:])
    spec = row["spec"]
    assert spec["run_id"] == run_id and spec["flag_ids"] == [FLAGS[0]] and isinstance(spec["seed"], int)
    assert row["run_dir"] == str(service.paths.runs / f"stage_b_{run_id}")
    assert [e["event"] for e in service.audit(run_id)] == ["run_started"]


# ------------------------------------------------------------------ estimate
def test_the_estimate_scales_with_episodes_and_says_when_the_cost_is_unknown(runs):
    service, session = runs
    one, ten = service.estimate_run(1), service.estimate_run(10)
    assert ten.input_tokens == 10 * one.input_tokens and ten.cost_usd is None
    assert "unknown" in service.estimate_run(25).describe()
    service.set_price(session, service.model(), 1.0, 1.0)
    assert service.estimate_run(2).cost_usd > 0


def test_the_estimate_learns_per_episode_from_finished_runs(runs):
    service, _ = runs
    service.store.run("INSERT INTO jobs(kind, payload, state, input_tokens, output_tokens, model, created) "
                      "VALUES ('stage_b', ?, 'done', 1000, 100, ?, ?)",
                      json.dumps({"run_id": "r", "n_episodes": 4, "resume": False}), service.model(), now())
    estimate = service.estimate_run(2)
    assert (estimate.input_tokens, estimate.output_tokens) == (500, 50)
    assert "measured from 1 run" in estimate.basis


# ------------------------------------------------------------------ the job (sandboxed builds)
@needs_os_sandbox
def test_a_two_episode_run_completes_with_a_summary_and_a_bundle(runs, monkeypatch):
    service, session = runs
    seen = []
    real = jobs.progress
    monkeypatch.setattr(jobs, "progress", lambda store, job_id, text: (seen.append(text), real(store, job_id, text)))
    run_id = _start(service, session)
    assert jobs.run_pending(service) == 1
    row = service.run(run_id)
    assert row["status"] == "complete", row
    assert row["summary"]["accepted"] == 2 and row["summary"]["planned"] == 2
    assert (Path(row["run_dir"]) / "bundle" / "observable" / "transactions.csv").is_file()
    assert seen.index("Writing episode 1 of 2") < seen.index("Writing episode 2 of 2")
    assert "Planning the episodes" in seen
    assert row["finished"]
    assert [e["event"] for e in service.audit(run_id)] == ["run_started", "run_finished"]
    assert "Complete" in service.run_report(run_id)

    monitoring = zipfile.ZipFile(io.BytesIO(service.run_download(session, run_id, "monitoring")[1]))
    assert all(n.startswith("observable/") for n in monitoring.namelist())
    for name in monitoring.namelist():
        text = monitoring.read(name).decode().lower()
        assert not any(flag in text for flag in FLAGS), name
    with pytest.raises(NotAllowed):
        service.resume_run(session, run_id)


@needs_os_sandbox
def test_a_killed_worker_leaves_the_run_stopped_and_resume_finishes_it(runs):
    service, session = runs
    calls = []

    def dying(slot, *args, **kwargs):
        if slot.index == 1 and not calls.count("died"):
            calls.append("died")
            raise KeyboardInterrupt  # the worker process is killed mid-slot
        calls.append(slot.index)
        return generator.generate_episode(slot, *args, **kwargs)

    service._stage_b_overrides["generate"] = dying
    run_id = _start(service, session)
    job = jobs.claim_next(service.store, pid=2**22 + 12345)  # a worker pid that is not alive
    assert job is not None
    with pytest.raises(KeyboardInterrupt):
        service.run_stage_b_job(job)
    jobs.recover(service.store)

    row = service.run(run_id)
    assert row["status"] == "stopped"
    assert "Finished episodes are kept; resume to finish the rest." in row["message"]
    outcome = Path(row["run_dir"]) / "slots" / "slot_000" / "outcome.json"
    before = (outcome.read_bytes(), outcome.stat().st_mtime_ns)

    new_job = service.resume_run(session, run_id)
    assert service.run(run_id)["job_id"] == new_job and service.run(run_id)["status"] == "queued"
    jobs.run_pending(service)
    assert service.run(run_id)["status"] == "complete"
    assert calls == [0, "died", 1]
    assert (outcome.read_bytes(), outcome.stat().st_mtime_ns) == before
    trail = [(e["event"], e["record"].get("status")) for e in service.audit(run_id)]
    assert trail == [("run_started", None), ("run_finished", "stopped"), ("run_resumed", None),
                     ("run_finished", "complete")]


@needs_os_sandbox
def test_a_detector_changed_before_the_job_fails_the_run_with_a_plain_message(runs):
    service, session = runs
    run_id = _start(service, session)
    detector = service.paths.card_dir(FLAGS[0]) / "detector.sql"
    detector.write_text(detector.read_text() + "\n-- edited\n")
    jobs.run_pending(service)
    row = service.run(run_id)
    assert row["status"] == "failed"
    assert FLAGS[0] in row["message"] and "Traceback" not in row["message"]
    assert "RunError" not in row["message"]


@needs_os_sandbox
def test_a_model_failure_stops_the_run_so_it_can_be_resumed(runs):
    service, session = runs

    def failing(slot, *args, **kwargs):
        raise BackendError("the model provider is not reachable")

    service._stage_b_overrides["generate"] = failing
    run_id = _start(service, session)
    jobs.run_pending(service)
    row = service.run(run_id)
    assert row["status"] == "stopped" and "not reachable" in row["message"]
    service._stage_b_overrides.pop("generate")
    service.resume_run(session, run_id)
    jobs.run_pending(service)
    assert service.run(run_id)["status"] == "complete"


def test_resuming_after_the_institution_changed_says_to_start_a_new_run(runs):
    from redflag_sim.world.institution import Profile

    service, session = runs
    run_id = _start(service, session)
    run_dir = Path(service.run(run_id)["run_dir"])
    run_dir.mkdir(parents=True)
    (run_dir / "institution.json").write_text(json.dumps({"version": 7, "sha256": "x" * 64}))
    service.store.run("UPDATE jobs SET state = 'failed', error = ? WHERE id = ?", jobs.CRASH_MESSAGE,
                      service.run(run_id)["job_id"])
    assert service.run(run_id)["status"] == "stopped"
    assert Profile.default().sha256() != "x" * 64
    with pytest.raises(NotAllowed, match="Start a new run"):
        service.resume_run(session, run_id)


# ------------------------------------------------------------------ downloads
def test_the_answer_download_needs_confirmation_and_every_download_is_audited(runs):
    service, session = runs
    run_id = fake_finished_run(service)
    with pytest.raises(NotAllowed, match="confirm"):
        service.run_download(session, run_id, "answer")
    with pytest.raises(NotAllowed):
        service.run_download(None, run_id, "monitoring")
    name, data = service.run_download(session, run_id, "answer", confirmed=True)
    assert name.endswith("_answer_key_PRIVATE.zip") and "answer/ground_truth.csv" in zipfile.ZipFile(
        io.BytesIO(data)).namelist()
    service.run_download(session, run_id, "monitoring")
    downloads = [e["record"] for e in service.audit(run_id) if e["event"] == "run_downloaded"]
    assert downloads == [{"kind": "answer"}, {"kind": "monitoring"}]


def test_downloads_are_refused_for_a_run_without_a_bundle(runs):
    service, session = runs
    run_id = _start(service, session)
    with pytest.raises(NotAllowed, match="finished"):
        service.run_download(session, run_id, "monitoring")


def fake_finished_run(service: Service, run_id: str = "run_20261124T100000Z_abcd") -> str:
    """A complete run row with a small bundle on disk (no pipeline)."""
    run_dir = service.paths.runs / f"stage_b_{run_id}"
    write_fake_bundle(run_dir / "bundle")
    spec = {"run_id": run_id, "flag_ids": [FLAGS[0]], "n_episodes": 2, "period_start": START.isoformat(),
            "period_end": END.isoformat(), "seed": 5}
    summary = {"accepted": 2, "planned": 2, "relaxations": [], "quarantined": [], "masked": [],
               "needs_review": [], "problems": []}
    service.store.run("INSERT INTO runs(run_id, spec, run_dir, status, summary, created, finished) "
                      "VALUES (?, ?, ?, 'complete', ?, ?, ?)", run_id, json.dumps(spec), str(run_dir),
                      json.dumps(summary), now(), now())
    return run_id


# ------------------------------------------------------------------ the CLI's runs
def test_a_run_started_from_the_cli_appears_in_the_app(tmp_path, monkeypatch):
    from redflag_sim import cli
    from redflag_sim.app.store import HOME_ENV
    from redflag_sim.stage_a import backends
    from redflag_sim.stage_b import pipeline
    from redflag_sim.stage_b.pipeline import RunResult

    home = tmp_path / "home"
    monkeypatch.setenv(HOME_ENV, str(home))
    monkeypatch.setenv("HOME", str(tmp_path))
    service = make_runs_service(home)
    approve_directly(service, FLAGS[0])
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"run_id": "run_cli_1", "flag_ids": [FLAGS[0]], "n_episodes": 2,
                                "period_start": START.isoformat(), "period_end": END.isoformat(), "seed": 3}))

    class Fake:
        label, spec = "fake", "fake:model"

    monkeypatch.setattr(backends, "make_backend", lambda *a, **k: Fake())

    def fake_run(spec, approved, author, run_dir, **kwargs):
        run_dir.mkdir(parents=True, exist_ok=True)
        return RunResult(run_dir, "short", ())

    monkeypatch.setattr(pipeline, "run_stage_b", fake_run)
    assert cli.main(["run", str(spec)]) == 0
    [row] = service.runs()
    assert row["run_id"] == "run_cli_1" and row["status"] == "short" and row["job_id"] is None
    assert row["finished"]


# ------------------------------------------------------------------ playbook questions left open by a re-route
def test_unanswered_playbook_questions_block_confirming_running_and_approval(tmp_path, monkeypatch):
    import yaml

    from redflag_sim import playbooks

    root = tmp_path / "playbooks"
    (root / "2A").mkdir(parents=True)
    (root / "2A" / "playbook.yaml").write_text(yaml.safe_dump(
        {"tag": "2A", "questions": [{"key": "who", "text": "Who sends the money?"}]}), encoding="utf-8")
    monkeypatch.setattr(playbooks, "ROOT", root)
    service = make_runs_service(tmp_path / "home")
    session = service.open_session(TOKEN, HEADERS)
    card_id = service.import_card(session, REPO / "cards" / FLAGS[0])
    tags = {"primary": {"tag": "2A", "p": 0.9}, "secondary": [], "reason": "", "router": "model",
            "unanswered": ["who"]}
    service.store.run("UPDATE cards SET tags = ? WHERE id = ?", json.dumps(tags), card_id)
    with pytest.raises(NotAllowed, match="Who sends the money"):
        service.confirm_meaning(session, card_id)
    service.store.run("UPDATE cards SET state = 'behavior_review' WHERE id = ?", card_id)
    assert "Answer on Meaning: Who sends the money?" in service.approval_blockers(card_id)


# ------------------------------------------------------------------ period and error fixes (2026-11-26)
def test_a_period_with_no_room_after_the_history_is_refused_and_creates_nothing(runs):
    service, session = runs
    with pytest.raises(AppError, match="at least 7 months"):
        _start(service, session, period_start=date(2026, 5, 1), period_end=date(2026, 10, 31))
    _nothing_created(service)


def test_the_default_period_is_twelve_full_months_and_leaves_room_for_the_history():
    from redflag_sim.app.service import default_period

    start, end = default_period(date(2026, 11, 26))
    assert (start, end) == (date(2025, 11, 1), date(2026, 10, 31))


def test_a_run_that_cannot_be_planned_fails_without_offering_a_resume(runs):
    from redflag_sim.stage_b.allocate import AllocationError

    service, session = runs

    def too_short(*args, **kwargs):
        raise AllocationError("the run period is too short: slot 0 needs 7 days, but only 0 are left")

    service._stage_b_overrides["planner"] = too_short
    run_id = _start(service, session)
    jobs.run_pending(service)
    row = service.run(run_id)
    assert row["status"] == "failed"
    assert "longer test period" in row["message"] and "resume" not in row["message"].lower()
    assert row["summary"]["resumable"] is False
    with pytest.raises(NotAllowed, match="Start a new run"):
        service.resume_run(session, run_id)


def test_a_connection_error_from_the_model_provider_stops_the_run_so_it_can_be_resumed(runs):
    import httpx
    import openai

    service, session = runs

    def unreachable(slot, *args, **kwargs):
        raise openai.APIConnectionError(request=httpx.Request("POST", "https://api.example.invalid"))

    service._stage_b_overrides["generate"] = unreachable
    run_id = _start(service, session)
    jobs.run_pending(service)
    row = service.run(run_id)
    assert row["status"] == "stopped"
    assert "couldn't reach the ai model" in row["message"].lower() and "resume" in row["message"].lower()
    service._stage_b_overrides.pop("generate")
    service.resume_run(session, run_id)
    jobs.run_pending(service)
    assert service.run(run_id)["status"] == "complete"
