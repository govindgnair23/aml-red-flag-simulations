"""The service layer end to end with fake authors, and every refusal on the way to approval."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from redflag_sim.app import jobs
from redflag_sim.app.service import AppError, NotAllowed, Session, list_approved_cards
from redflag_sim.app.store import AppPaths

from .conftest import (
    CASH,
    HEADERS,
    TOKEN,
    ScriptedModel,
    detector_replies,
    example_replies,
    intake_replies,
    make_service,
    needs_os_sandbox,
)


def _agree_all(service, session, card_id: str) -> None:
    for s in service.scenarios(card_id):
        service.answer_scenario(session, card_id, s.id, "agree")


@needs_os_sandbox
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
    service.answer_edge(session, card_id, question.id, "no", confirm_change=True)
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
    before = {p.relative_to(card_dir): p.read_bytes() for p in card_dir.rglob("*") if p.is_file()}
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
    assert {p.relative_to(card_dir): p.read_bytes() for p in card_dir.rglob("*") if p.is_file()} == before


def test_default_paths_use_the_platform_data_dir(monkeypatch) -> None:
    monkeypatch.delenv("REDFLAG_SIM_APP_HOME", raising=False)

    assert "redflag-sim" in str(AppPaths.default().home)


def test_reversing_the_main_example_is_refused(reviewed) -> None:
    service, session, card_id = reviewed
    positive = service.scenarios(card_id)[0]
    assert positive.settings == {}

    with pytest.raises(AppError, match="main example"):
        service.answer_scenario(session, card_id, positive.id, "disagree", wrong_part="verdict")
    assert not list((service.paths.card_dir(card_id) / "examples").glob("user_*.json"))


def test_a_disagreement_that_changes_nothing_blocks_approval(reviewed) -> None:
    service, session, card_id = reviewed
    _ready(service, session, card_id)
    scenario = service.scenarios(card_id)[1]

    service.answer_scenario(session, card_id, scenario.id, "disagree", wrong_part="parameter",
                            ref="c3.min_count", value=3)  # the same value: the card does not change

    assert service.card(card_id).version == 1
    with pytest.raises(NotAllowed, match="disagreed"):
        service.approve(session, card_id)


def test_edge_yes_through_the_service_sets_rolling_hours_and_reopens(reviewed) -> None:
    service, session, card_id = reviewed
    [question] = service.questions(card_id)

    service.answer_edge(session, card_id, question.id, "yes", confirm_change=True)

    card = service.card(card_id)
    assert (card.param("c4.max_days").semantics, card.version) == ("rolling_hours", 2)
    assert service.card_state(card_id) == "meaning_approved"
    with pytest.raises(NotAllowed):
        service.approve(session, card_id)


def test_an_exclusion_survives_a_new_version(reviewed) -> None:
    service, session, card_id = reviewed
    [question] = service.questions(card_id)
    service.exclude_edge(session, card_id, question.id, (1, 4), confirm_change=True)  # narrows the range: version 2
    assert service.card(card_id).version == 2

    assert question.id in {r["question"] for r in service.edge_records(card_id)}


def test_excluding_an_approved_card_is_a_plain_refusal(reviewed) -> None:
    service, session, card_id = reviewed
    _ready(service, session, card_id)
    service.approve(session, card_id)

    with pytest.raises(NotAllowed, match="cannot exclude"):
        service.exclude(session, card_id)


def test_recovery_leaves_a_job_whose_worker_is_alive(reviewed) -> None:
    import os

    service, _, card_id = reviewed
    live = jobs.submit(service.store, "diagnostic_sleep", card_id=card_id)
    dead = jobs.submit(service.store, "diagnostic_sleep", card_id=card_id)
    service.store.run("UPDATE jobs SET state = 'running', pid = ? WHERE id = ?", os.getpid(), live)
    service.store.run("UPDATE jobs SET state = 'running', pid = ? WHERE id = ?", 999_999, dead)

    assert service.recover_jobs() == 1
    assert jobs.get(service.store, live)["state"] == "running"
    assert jobs.get(service.store, dead)["state"] == "failed"
    jobs.finish(service.store, dead)  # a late finish from a recovered job does not flip it back
    assert jobs.get(service.store, dead)["state"] == "failed"


def test_evidence_pack_flags_a_detector_changed_after_approval(reviewed) -> None:
    import io
    import zipfile

    service, session, card_id = reviewed
    _ready(service, session, card_id)
    service.approve(session, card_id)
    detector = service.paths.card_dir(card_id) / "detector.sql"
    detector.write_text(detector.read_text() + "\n-- edited\n")

    text = zipfile.ZipFile(io.BytesIO(service.evidence_pack(card_id))).read("detector.sha256").decode()

    assert "(now)" in text and "(approved)" in text and "changed after approval" in text


def test_import_keeps_the_card_file_as_written(reviewed) -> None:
    service, _, card_id = reviewed
    original = (CASH / "card.yaml").read_text()

    imported = (service.paths.card_dir(card_id) / "card.yaml").read_text()

    # Only the status line may differ (and it changes as the card moves through the steps).
    strip = [line for line in original.splitlines() if not line.startswith("status:")]
    assert [line for line in imported.splitlines() if not line.startswith("status:")] == strip


def _rejected_item(service, session) -> int:
    """An intake item the AI triaged as not observable (like the MSB foreign-agent flag)."""
    from redflag_sim.intake.author import IntakeItem
    from redflag_sim.intake.extract import Statement

    sid = service.store.run("INSERT INTO submissions(document, kind, created) VALUES ('Doc', 'text', 'now')")
    item = IntakeItem(Statement("s1", "An MSB sends repeated foreign-agent-directed round-dollar payments.", ""),
                      "not_observable", "Foreign agents cannot be identified.", status="not_observable")
    service._store_item(sid, item)
    return service.intake_items()[-1]["id"]


def test_override_to_observable_drafts_a_card(tmp_path: Path) -> None:
    import yaml
    from langchain_core.messages import AIMessage
    from stage_a.fakes import call, write

    card = yaml.safe_load((CASH / "card.yaml").read_text()) | {"id": "rf_msb_round_wires"}
    model = ScriptedModel(replies=[
        write("/triage.json", '{"class": "not_observable", "reason": "Foreign agents are not visible."}', "t1"),
        AIMessage(content="not observable"),
        call("edit_file", {"file_path": "/triage.json", "old_string": "not_observable", "new_string": "profile"}, "e1"),
        write("/card.yaml", yaml.safe_dump(card, sort_keys=False), "c1"),
        AIMessage(content="drafted"),
    ])
    service = make_service(tmp_path / "home", model)
    session = service.open_session(TOKEN, HEADERS)
    item_id = _rejected_item(service, session)

    job = service.override_triage(session, item_id, "profile")
    assert service.override_triage(session, item_id, "profile") == job  # no duplicate while queued
    jobs.run_pending(service)

    item = next(i for i in service.intake_items() if i["id"] == item_id)
    assert item["card_id"] == "rf_msb_round_wires" and item["status"] == "draft"
    assert service.card_state("rf_msb_round_wires") == "draft"


def test_override_that_cannot_be_drafted_stays_visible_and_can_be_retried(tmp_path: Path) -> None:
    from langchain_core.messages import AIMessage
    from stage_a.fakes import write

    replies = [write("/triage.json", '{"class": "not_observable", "reason": "Nothing to see."}', "t"),
               AIMessage(content="no")] * 3
    service = make_service(tmp_path / "home", ScriptedModel(replies=list(replies)))
    session = service.open_session(TOKEN, HEADERS)
    item_id = _rejected_item(service, session)

    service.override_triage(session, item_id, "profile")
    jobs.run_pending(service)

    item = next(i for i in service.intake_items() if i["id"] == item_id)
    assert item["card_id"] is None and item["status"] == "needs_attention"
    assert item["override"] == "profile" and item["triage"] == "profile"
    assert "could not draft" in item["reason"]
    assert service.override_triage(session, item_id, "profile") is not None  # "Try again" queues a new job


def test_delete_drops_the_red_flag_and_its_data_and_allows_a_fresh_start(reviewed) -> None:
    service, session, card_id = reviewed
    _ready(service, session, card_id)
    service.approve(session, card_id)
    runs = list(service.paths.runs.glob(f"{card_id}_v*"))
    assert runs and service.answers(card_id)

    service.delete_card(session, card_id)

    assert service.store.one("SELECT id FROM cards WHERE id = ?", card_id) is None
    assert not service.paths.card_dir(card_id).exists()
    assert not any(r.exists() for r in runs)
    for table in ("stage_a", "answers", "jobs"):
        assert service.store.all(f"SELECT * FROM {table} WHERE card_id = ?", card_id) == []
    [tombstone] = service.audit(card_id)
    assert tombstone["event"] == "deleted" and tombstone["record"]["was_approved"] is True
    assert list_approved_cards(service.paths) == []
    source = CASH  # start over: the same red flag can be added again
    assert service.import_card(session, source) == card_id
    assert service.card_state(card_id) == "draft"


def test_delete_is_refused_without_a_session_or_while_a_check_runs(reviewed) -> None:
    service, session, card_id = reviewed

    with pytest.raises(NotAllowed):
        service.delete_card(None, card_id)
    jobs.submit(service.store, "diagnostic_sleep", card_id=card_id)
    with pytest.raises(NotAllowed, match="running"):
        service.delete_card(session, card_id)
    assert service.paths.card_dir(card_id).exists()


def test_removing_a_triage_entry_removes_its_card_too(tmp_path: Path) -> None:
    service = make_service(tmp_path / "home")
    session = service.open_session(TOKEN, HEADERS)
    lonely = _rejected_item(service, session)  # no card
    service.import_card(session, CASH)
    service.store.run(
        "INSERT INTO intake_items(submission_id, statement, citation, triage, reason, status, card_id, created) "
        "VALUES (1, 'Structuring', '', 'transactions', 'Visible.', 'draft', 'rf_cash_structuring', 'now')")
    with_card = service.intake_items()[-1]["id"]

    service.delete_intake_item(session, lonely)
    service.delete_intake_item(session, with_card)

    assert service.intake_items() == []
    assert service.cards() == [] and not service.paths.card_dir("rf_cash_structuring").exists()


def test_intake_stores_internal_tags_on_the_card_and_in_the_audit(tmp_path: Path) -> None:
    service = make_service(tmp_path / "home", ScriptedModel(replies=intake_replies()))
    session = service.open_session(TOKEN, HEADERS)

    service.submit_text(session, "Customers may make several cash deposits just under $10,000.")
    jobs.run_pending(service)

    [item] = service.intake_items()
    tags = service.card_tags(item["card_id"])
    assert tags["primary"] == {"tag": "1A", "p": 0.9} and tags["secondary"] == [{"tag": "5A", "p": 0.6}]
    assert json.loads(item["tags"]) == tags
    [drafted] = [e for e in service.audit(item["card_id"]) if e["event"] == "drafted"]
    assert drafted["record"]["tags"] == tags


def _question_service(tmp_path: Path, *after):
    from langchain_core.messages import AIMessage

    from .conftest import routing_reply

    split = AIMessage(content='{"red_flags": [{"text": "An MSB sends payments directed by foreign agents.", '
                              '"citation": "page 3"}]}')
    model = ScriptedModel(replies=[split, routing_reply("8", 0.6, '[{"tag": "1A", "p": 0.5}]',
                                                        "Who directed the payments is not in the data."), *after])
    service = make_service(tmp_path / "home", model)
    session = service.open_session(TOKEN, HEADERS)
    service.submit_text(session, "An MSB sends payments directed by foreign agents.")
    jobs.run_pending(service)
    [item] = service.intake_items()
    return service, session, item


def test_an_uncertain_exclusion_asks_and_yes_drafts_a_card(tmp_path: Path) -> None:
    import yaml
    from langchain_core.messages import AIMessage
    from stage_a.fakes import write

    card = yaml.safe_load((CASH / "card.yaml").read_text()) | {"id": "rf_msb_wires"}
    service, session, item = _question_service(tmp_path, write("/triage.json", '{"class": "transactions", '
                                               '"reason": "Wires are visible."}', "t"),
                                               write("/card.yaml", yaml.safe_dump(card, sort_keys=False), "c"),
                                               AIMessage(content="drafted"))
    assert (item["status"], item["card_id"]) == ("question", None)
    assert item["reason"] == "Who directed the payments is not in the data."

    service.answer_triage_question(session, item["id"], True)
    jobs.run_pending(service)

    [item] = service.intake_items()
    assert item["card_id"] == "rf_msb_wires" and service.card_state("rf_msb_wires") == "draft"
    assert service.card_tags("rf_msb_wires")["primary"]["tag"] == "8"  # the routing is kept for playbooks
    with pytest.raises(AppError):
        service.answer_triage_question(session, item["id"], False)  # already answered


def test_an_uncertain_exclusion_answered_no_is_left_out(tmp_path: Path) -> None:
    service, session, item = _question_service(tmp_path)

    assert service.answer_triage_question(session, item["id"], False) is None

    [item] = service.intake_items()
    assert (item["status"], item["override"], item["card_id"]) == ("not_observable", "not_observable", None)


def test_an_older_home_gets_the_tags_columns(tmp_path: Path) -> None:
    import sqlite3

    from redflag_sim.app.store import Store

    db = tmp_path / "app.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE cards (id TEXT PRIMARY KEY, state TEXT NOT NULL, version INTEGER NOT NULL, "
                "triage TEXT, reason TEXT, stage_a_version INTEGER, detector_sha256 TEXT, approved_version INTEGER,"
                " approved_sha256 TEXT, created TEXT NOT NULL, updated TEXT NOT NULL)")
    con.commit()
    con.close()

    store = Store(db)

    assert "tags" in {r["name"] for r in store.all("PRAGMA table_info(cards)")}
    assert "tags" in {r["name"] for r in store.all("PRAGMA table_info(intake_items)")}


def test_routing_backend_defaults_to_the_model(tmp_path: Path) -> None:
    from redflag_sim.intake.routing import ModelRouter

    service = make_service(tmp_path / "home", ScriptedModel(replies=[]))
    assert isinstance(service._router(service._author()), ModelRouter)


def test_jev_backend_without_a_key_falls_back_and_the_audit_says_why(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("JEV_API_KEY", raising=False)
    service = make_service(tmp_path / "home", ScriptedModel(replies=intake_replies()))
    service.store.set_setting("routing_backend", "jev")
    session = service.open_session(TOKEN, HEADERS)

    service.submit_text(session, "Customers may make several cash deposits just under $10,000.")
    jobs.run_pending(service)

    [item] = service.intake_items()
    tags = service.card_tags(item["card_id"])
    assert tags["router"].startswith("model:") and tags["primary"]["tag"] == "1A"
    assert tags["fallback"] == {"from": "jev", "reason": "no key (JEV_API_KEY is not set)"}
    [drafted] = [e for e in service.audit(item["card_id"]) if e["event"] == "drafted"]
    assert drafted["record"]["tags"]["fallback"]["from"] == "jev"


def test_settings_never_list_the_internal_routing_key(tmp_path: Path, memory_keyring) -> None:
    service = make_service(tmp_path / "home")
    session = service.open_session(TOKEN, HEADERS)
    service.set_api_key(session, "jev", "jk-test")

    view = service.settings_view()
    assert "jev" not in json.dumps(view).lower()
    assert memory_keyring.store[("redflag-sim", "JEV_API_KEY")] == "jk-test"


def test_rerouting_a_changed_meaning_asks_only_the_new_questions(tmp_path: Path, monkeypatch) -> None:
    import yaml

    from redflag_sim import playbooks

    from .conftest import routing_reply

    root = tmp_path / "playbooks"
    for tag, keys in {"1A": ["amount_band"], "2A": ["who", "amount_band"], "5A": ["change"]}.items():
        (root / tag).mkdir(parents=True)
        (root / tag / "playbook.yaml").write_text(yaml.safe_dump(
            {"tag": tag, "questions": [{"key": k, "text": f"Question {k}?"} for k in keys]}), encoding="utf-8")
    monkeypatch.setattr(playbooks, "ROOT", root)
    model = ScriptedModel(replies=[*intake_replies(), routing_reply("2A", 0.9, '[{"tag": "1A", "p": 0.7}]')])
    service = make_service(tmp_path / "home", model)
    session = service.open_session(TOKEN, HEADERS)
    service.submit_text(session, "Customers may make several cash deposits just under $10,000.")
    jobs.run_pending(service)
    [item] = service.intake_items()
    card_id = item["card_id"]
    assert service.card(card_id).tags == ("1A", "5A") and service.unanswered_questions(card_id) == []
    version = service.card(card_id).version

    service.reroute(session, card_id, "Cash deposits far above what this customer's job would explain.")
    jobs.run_pending(service)

    card = service.card(card_id)
    assert card.tags == ("2A", "1A") and set(card.playbooks) == {"2A", "1A"} and card.version == version + 1
    assert service.unanswered_questions(card_id) == ["who"]
    [rerouted] = [e for e in service.audit(card_id) if e["event"] == "rerouted"]
    assert rerouted["record"]["tags"]["primary"]["tag"] == "2A" and set(rerouted["record"]["playbooks"]) == {"2A", "1A"}
    with pytest.raises(NotAllowed):
        service.reroute(None, card_id, "x")
