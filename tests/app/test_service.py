"""The service layer end to end with fake authors, and every refusal on the way to approval."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from redflag_sim.app import jobs
from redflag_sim.app.service import NotAllowed, Session, list_approved_cards
from redflag_sim.app.store import AppPaths
from redflag_sim.stage_a.examples import POSITIVE

from .conftest import (
    CASH,
    FIXTURES,
    HEADERS,
    TOKEN,
    ScriptedModel,
    detector_replies,
    example_replies,
    intake_replies,
    make_service,
)


def _agree_all(service, session, card_id: str) -> None:
    for s in service.scenarios(card_id):
        service.answer_scenario(session, card_id, s.id, "agree")


def test_end_to_end_paste_to_approval(tmp_path: Path) -> None:
    model = ScriptedModel(replies=[*intake_replies(), *example_replies(), *detector_replies(n=1),
                                   *detector_replies(n=2)])
    service = make_service(tmp_path / "home", model)
    session = service.open_session(TOKEN, HEADERS)

    # paste text -> draft
    service.submit_text(session, "Customers may make several cash deposits just under $10,000.")
    assert jobs.run_pending(service) == 1
    [item] = service.intake_items()
    assert (item["triage"], item["card_id"]) == ("transactions", "rf_cash_structuring")
    card_id = item["card_id"]
    assert service.card_state(card_id) == "draft"

    # meaning approved -> Stage A
    with pytest.raises(NotAllowed):
        service.start_stage_a(session, card_id)
    service.confirm_meaning(session, card_id)
    service.start_stage_a(session, card_id)
    jobs.run_pending(service)
    assert service.recent_jobs()[0]["state"] == "done", service.recent_jobs()[0]["error"]
    assert service.card_state(card_id) == "behavior_review"

    # answers: scenarios agreed; the edge question settles semantics -> version 2, rerun
    _agree_all(service, session, card_id)
    [question] = service.questions(card_id)
    assert service.approval_blockers(card_id) == [f"Edge question not settled: {question.text}"]
    service.answer_edge(session, card_id, question.id, "no")
    assert service.card(card_id).version == 2 and service.card_state(card_id) == "meaning_approved"
    service.start_stage_a(session, card_id)
    jobs.run_pending(service)
    assert service.card_state(card_id) == "behavior_review"
    assert service.questions(card_id) == []  # calendar days now confirmed
    _agree_all(service, session, card_id)

    record = service.approve(session, card_id)

    assert service.card_state(card_id) == "approved"
    assert record["card_version"] == 2 and record["detector_sha256"]
    assert [c.card_id for c in list_approved_cards(service.paths)] == [card_id]
    assert service.card(card_id).status == "approved"
    assert any(a["event"] == "approved" for a in service.audit(card_id))


# --------------------------------------------------------------------------- refusals
@pytest.fixture(scope="module")
def reviewed_home(tmp_path_factory) -> Path:
    """A home with the cash card past Stage A, waiting for behavior answers."""
    home = tmp_path_factory.mktemp("reviewed") / "home"
    service = make_service(home, ScriptedModel(replies=detector_replies()))
    session = service.open_session(TOKEN, HEADERS)
    source = tmp_path_factory.mktemp("src") / "rf_cash_structuring"
    shutil.copytree(CASH, source)
    shutil.copyfile(FIXTURES / "structuring_positive.py", source / "examples" / f"{POSITIVE}.py")
    service.import_card(session, source)
    service.confirm_meaning(session, "rf_cash_structuring")
    service.start_stage_a(session, "rf_cash_structuring")
    jobs.run_pending(service)
    assert service.card_state("rf_cash_structuring") == "behavior_review"
    return home


@pytest.fixture
def reviewed(reviewed_home, tmp_path):
    home = tmp_path / "home"
    shutil.copytree(reviewed_home, home)
    service = make_service(home, ScriptedModel(replies=detector_replies()))
    return service, service.open_session(TOKEN, HEADERS), "rf_cash_structuring"


def _ready(service, session, card_id) -> None:
    _agree_all(service, session, card_id)
    for question in service.questions(card_id):
        service.exclude_edge(session, card_id, question.id)  # 6 days already lies outside [1, 5]
    assert service.approval_blockers(card_id) == []


def test_approve_needs_a_launch_token_session(reviewed) -> None:
    service, session, card_id = reviewed
    _ready(service, session, card_id)

    with pytest.raises(NotAllowed, match="launcher"):
        service.open_session(None, HEADERS)
    with pytest.raises(NotAllowed, match="launcher"):
        service.open_session("wrong-token", HEADERS)
    with pytest.raises(NotAllowed):
        service.approve(None, card_id)
    with pytest.raises(NotAllowed):
        service.approve(Session("forged"), card_id)
    other = make_service(service.paths.home)  # another process: sessions are not shared
    with pytest.raises(NotAllowed):
        other.approve(session, card_id)
    assert service.card_state(card_id) == "behavior_review"
    service.approve(session, card_id)
    assert service.card_state(card_id) == "approved"


def test_bad_origin_or_host_gets_no_session(reviewed) -> None:
    service, _, _ = reviewed

    with pytest.raises(NotAllowed, match="Origin"):
        service.open_session(TOKEN, {**HEADERS, "Origin": "http://evil.example"})
    with pytest.raises(NotAllowed, match="Host"):
        service.open_session(TOKEN, {"Host": "evil.example"})


def test_not_sure_blocks_until_resolved(reviewed) -> None:
    service, session, card_id = reviewed
    _ready(service, session, card_id)
    first = service.scenarios(card_id)[0]

    service.answer_scenario(session, card_id, first.id, "not_sure")

    with pytest.raises(NotAllowed, match="not sure"):
        service.approve(session, card_id)
    service.answer_scenario(session, card_id, first.id, "agree")
    service.approve(session, card_id)


def test_unanswered_edge_question_blocks(reviewed) -> None:
    service, session, card_id = reviewed
    _agree_all(service, session, card_id)
    [question] = service.questions(card_id)
    service.answer_edge(session, card_id, question.id, "not_sure")

    with pytest.raises(NotAllowed, match="Edge question"):
        service.approve(session, card_id)


def test_stale_version_is_refused(reviewed) -> None:
    service, session, card_id = reviewed
    _ready(service, session, card_id)

    service.edit_param(session, card_id, "c3.min_count", 4)

    assert service.card_state(card_id) == "meaning_approved" and service.card(card_id).version == 2
    with pytest.raises(NotAllowed, match="current version"):
        service.approve(session, card_id)


def test_detector_changed_after_stage_a_is_refused(reviewed) -> None:
    service, session, card_id = reviewed
    _ready(service, session, card_id)
    detector = service.paths.card_dir(card_id) / "detector.sql"

    detector.write_text(detector.read_text() + "\n-- edited by hand\n")

    with pytest.raises(NotAllowed, match="detector changed"):
        service.approve(session, card_id)


def test_edit_after_approval_drops_out_of_approved(reviewed) -> None:
    service, session, card_id = reviewed
    _ready(service, session, card_id)
    service.approve(session, card_id)
    assert [c.card_id for c in list_approved_cards(service.paths)] == [card_id]

    service.edit_param(session, card_id, "c2.min_amount", 7500)

    assert service.card_state(card_id) == "meaning_approved"
    assert service.card(card_id).version == 2
    assert list_approved_cards(service.paths) == []


def test_hand_edited_detector_is_not_listed_as_approved(reviewed) -> None:
    service, session, card_id = reviewed
    _ready(service, session, card_id)
    service.approve(session, card_id)
    detector = service.paths.card_dir(card_id) / "detector.sql"

    detector.write_text(detector.read_text().replace("count(*) >= 3", "count(*) >= 2"))

    assert list_approved_cards(service.paths) == []
    assert service.card_state(card_id) == "approved"  # the record stands; the run guard refuses it


def test_disagreeing_on_a_verdict_adds_a_user_example(reviewed) -> None:
    service, session, card_id = reviewed
    scenario = service.scenarios(card_id)[1]

    service.answer_scenario(session, card_id, scenario.id, "disagree", wrong_part="verdict")

    examples = list((service.paths.card_dir(card_id) / "examples").glob("user_*.json"))
    assert len(examples) == 1
    assert json.loads(examples[0].read_text())["settings"] == scenario.settings
    assert service.card_state(card_id) == "meaning_approved" and service.card(card_id).version == 2


def test_evidence_pack_hash_matches_the_detector(reviewed) -> None:
    import hashlib
    import io
    import zipfile

    service, session, card_id = reviewed
    _ready(service, session, card_id)
    service.approve(session, card_id)

    z = zipfile.ZipFile(io.BytesIO(service.evidence_pack(card_id)))

    names = set(z.namelist())
    assert {"card.yaml", "detector.sql", "detector.sha256", "stage_a.json", "answers.json", "audit.json"} <= names
    digest = z.read("detector.sha256").decode().split()[0]
    assert digest == hashlib.sha256(z.read("detector.sql")).hexdigest()
    assert digest == hashlib.sha256((service.paths.card_dir(card_id) / "detector.sql").read_bytes()).hexdigest()
    audit = json.loads(z.read("audit.json"))
    assert any(a["event"] == "approved" and a["record"]["detector_sha256"] == digest for a in audit)


def test_keys_are_write_only(reviewed, memory_keyring) -> None:
    service, session, _ = reviewed
    secret = "sk-test-0123456789abcdef"

    service.set_api_key(session, "openai", secret)

    view = service.settings_view()
    assert view["keys"]["openai"] == "set" and view["keys"]["anthropic"] == "not set"
    assert secret not in json.dumps(view)
    assert secret.encode() not in service.paths.db.read_bytes()
    assert memory_keyring.store[("redflag-sim", "OPENAI_API_KEY")] == secret
    with pytest.raises(NotAllowed):
        service.set_api_key(None, "openai", "x")


def test_edits_are_refused_while_a_check_runs(reviewed) -> None:
    service, session, card_id = reviewed
    jobs.submit(service.store, "diagnostic_sleep", card_id=card_id, payload={"seconds": 0})

    with pytest.raises(NotAllowed, match="running"):
        service.edit_param(session, card_id, "c3.min_count", 4)
    assert service.approval_blockers(card_id) == ["A check is still running."]


def test_estimate_before_a_job(reviewed) -> None:
    service, session, _ = reviewed

    assert service.estimate_stage_a().cost_usd is None
    service.set_price(session, service.model(), 2.0, 8.0)
    assert service.estimate_stage_a().cost_usd > 0


def test_killed_worker_job_is_marked_failed_and_card_untouched(reviewed) -> None:
    import os
    import signal
    import time

    service, _, card_id = reviewed
    card_dir = service.paths.card_dir(card_id)
    before = {p.name: p.read_bytes() for p in card_dir.rglob("*") if p.is_file()}
    job = jobs.submit(service.store, "diagnostic_sleep", card_id=card_id, payload={"seconds": 60})
    worker = jobs.start_worker(service.paths.home, env={})
    try:
        deadline = time.time() + 20
        while jobs.get(service.store, job)["state"] != "running":
            assert time.time() < deadline, "worker never picked up the job"
            time.sleep(0.1)
    finally:
        os.killpg(worker.pid, signal.SIGKILL)
        worker.wait()

    restarted = make_service(service.paths.home)
    assert restarted.recover_jobs() == 1
    failed = jobs.get(restarted.store, job)
    assert failed["state"] == "failed" and "app stopped" in failed["error"]
    assert {p.name: p.read_bytes() for p in card_dir.rglob("*") if p.is_file()} == before


def test_default_paths_use_the_platform_data_dir(monkeypatch) -> None:
    monkeypatch.delenv("REDFLAG_SIM_APP_HOME", raising=False)

    assert "redflag-sim" in str(AppPaths.default().home)
