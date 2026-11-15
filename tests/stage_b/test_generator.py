"""The generator agent and its repair loop, offline with a scripted model."""

from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from stage_a.fakes import ScriptedModel, call, write

from redflag_sim.stage_b import accept, generator
from redflag_sim.stage_b.accept import ApprovedDetector
from redflag_sim.stage_b.generator import generate_episode, generator_message

from .conftest import FIXTURES, REPO
from .test_accept import SQL_WORDS, _slot

TEMPLATE = (FIXTURES / "structuring_episode.py").read_text()


@pytest.fixture(scope="module")
def approved(structuring_card, funnel_card):
    return [
        ApprovedDetector.from_files(card, REPO / "cards" / card.id / "detector.sql")
        for card in (structuring_card, funnel_card)
    ]


@pytest.fixture
def detector_runs(monkeypatch):
    calls = []
    real = accept.run_detector

    def counting(detector, observable_dir, **kwargs):
        calls.append(detector)
        return real(detector, observable_dir, **kwargs)

    monkeypatch.setattr(accept, "run_detector", counting)
    return calls


def _with(**knobs) -> str:
    text = TEMPLATE
    for name, value in knobs.items():
        line = next(line for line in text.splitlines() if line.startswith(f"{name} = "))
        text = text.replace(line, f"{name} = {value}")
    return text


def _edit(old: str, new: str, call_id: str) -> AIMessage:
    return call("edit_file", {"file_path": "/episode.py", "old_string": old, "new_string": new}, call_id)


def _check(call_id: str) -> AIMessage:
    return call("run_episode", {}, call_id)


DONE = AIMessage(content="A pharmacist splits cash across two accounts.")


def _attempt_messages(model: ScriptedModel) -> list[str]:
    """The first human message of each attempt, in order."""
    seen: list[str] = []
    for batch in model.received:
        for message in batch:
            if isinstance(message, HumanMessage) and message.text not in seen:
                seen.append(message.text)
    return seen


def _assert_isolated(model: ScriptedModel, workspace, approved):
    received = model.seen_text()
    for d in approved:
        for line in d.detector.read_text().splitlines():
            if len(line.strip()) >= 15:
                assert line.strip() not in received
        assert d.sha256 not in received
    assert "detector" not in "\n".join(_attempt_messages(model)).lower()
    assert not [p for p in workspace.rglob("*") if p.name.startswith("detector")]
    assert sorted(p.name for p in (workspace / "cards").iterdir()) == ["rf_cash_structuring.yaml"]


def test_success_first_time(tmp_path, approved, detector_runs):
    model = ScriptedModel(replies=[write("/episode.py", TEMPLATE, "w1"), _check("r1"), _check("r2"), DONE])
    ws = tmp_path / "ws"
    outcome = generate_episode(_slot(), approved, ws, model)
    assert outcome.status == "accepted", outcome.attempts
    assert len(outcome.attempts) == 1
    assert outcome.script.read_text() == TEMPLATE
    assert not outcome.script.resolve().is_relative_to(ws.resolve())
    assert [label.flag_id for label in outcome.result.labels] == ["rf_cash_structuring"]
    assert len(detector_runs) == len(approved)  # once per attempt, not per run_episode call
    reports = [m.text for m in model.received[-1] if isinstance(m, ToolMessage) and m.name == "run_episode"]
    assert len(reports) == 2 and all(r.startswith("OK: the episode built") for r in reports)
    _assert_isolated(model, ws, approved)


def test_fail_fail_succeed_feeds_each_attempt_the_previous_feedback(tmp_path, approved, detector_runs):
    model = ScriptedModel(replies=[
        write("/episode.py", _with(PARTIAL_TAG=True), "w1"), _check("r1"),
        write("/notes.txt", "scratch", "n1"), DONE,
        _edit("PARTIAL_TAG = True", "PARTIAL_TAG = False", "e1"),
        _edit("HISTORY_BURST = False", "HISTORY_BURST = True", "e2"), _check("r2"), _check("r3"), DONE,
        _edit("HISTORY_BURST = True", "HISTORY_BURST = False", "e3"), _check("r4"), DONE,
    ])
    ws = tmp_path / "ws"
    outcome = generate_episode(_slot(), approved, ws, model)
    assert outcome.status == "accepted", [a.feedback for a in outcome.attempts]
    assert [a.status for a in outcome.attempts] == ["repairable", "repairable", "accepted"]
    messages = _attempt_messages(model)
    assert len(messages) == 3
    assert "some of the tagged activity isn't part of the pattern" in messages[1]
    assert "outside the tagged red flag" in messages[2]
    assert "attempt 3 of 3" in messages[2]
    assert len(detector_runs) == 3 * len(approved)
    assert not (ws / "notes.txt").exists()  # stray files are cleared before each attempt
    assert not (ws / "feedback.md").exists() or "outside the tagged" in (ws / "feedback.md").read_text()
    _assert_isolated(model, ws, approved)


def test_three_failures_give_a_failed_slot_with_reasons(tmp_path, approved, detector_runs):
    model = ScriptedModel(replies=[
        write("/episode.py", _with(PARTIAL_TAG=True), "w1"), _check("r1"), DONE, DONE, DONE,
    ])
    outcome = generate_episode(_slot(), approved, tmp_path / "ws", model)
    assert outcome.status == "failed"
    assert len(outcome.attempts) == 3
    assert any("some of the tagged activity" in r for r in outcome.reasons)
    assert outcome.script is None
    assert len(detector_runs) == 3 * len(approved)


def test_a_persistent_disagreement_quarantines_the_slot(tmp_path, approved, detector_runs):
    model = ScriptedModel(replies=[write("/episode.py", _with(SPLIT=True), "w1"), _check("r1"), DONE, DONE])
    outcome = generate_episode(_slot(), approved, tmp_path / "ws", model)
    assert outcome.status == "quarantined"
    assert [a.status for a in outcome.attempts] == ["repairable", "quarantined"]
    assert outcome.disagreements == {"rf_cash_structuring": 2}


def test_no_script_is_a_failed_attempt_without_detector_runs(tmp_path, approved, detector_runs):
    model = ScriptedModel(replies=[DONE, write("/episode.py", TEMPLATE, "w1"), DONE])
    outcome = generate_episode(_slot(), approved, tmp_path / "ws", model)
    assert outcome.status == "accepted"
    assert outcome.attempts[0].feedback == (generator.NO_SCRIPT,)
    assert len(detector_runs) == len(approved)


def test_workspace_holds_only_the_slot_cards_and_feedback(tmp_path, approved):
    ws = tmp_path / "ws"
    (ws / "cards").mkdir(parents=True)
    (ws / "cards" / "rf_funnel_account.yaml").write_text("left over")
    (ws / ".runs").mkdir()
    model = ScriptedModel(replies=[DONE, DONE, DONE])
    generate_episode(_slot(), approved, ws, model)
    names = sorted(p.relative_to(ws).as_posix() for p in ws.rglob("*"))
    assert names == ["cards", "cards/rf_cash_structuring.yaml", "feedback.md", "slot.json"]


def test_run_dir_inside_the_workspace_is_refused(tmp_path, approved):
    ws = tmp_path / "ws"
    with pytest.raises(ValueError, match="outside"):
        generate_episode(_slot(), approved, ws, ScriptedModel(replies=[]), run_dir=ws / "pipeline")


def test_message_and_prompt_have_no_detector_words(structuring_card):
    message = generator_message(_slot(), {"rf_cash_structuring": structuring_card}, ["fix this"], 2)
    assert "fix this" in message and "attempt 2 of 3" in message
    assert "detector" not in message.lower()
    prompt = generator.system_prompt()
    assert "{world_api}" not in prompt and "World(seed=SEED, branch_seed=BRANCH_SEED)" in prompt
    assert "detector" not in prompt.lower()
    assert not SQL_WORDS.search(message)


def test_generator_prompt_shows_the_institution_profile():
    from redflag_sim.world.institution import Profile, prompt_text

    data = Profile.default().to_dict()
    data["offered"] = [c for c in data["offered"] if c != "WIRE_OUT"]
    profile = Profile.from_dict(data)
    prompt = generator.system_prompt(profile)
    assert "{institution}" not in prompt
    assert prompt_text(profile) in prompt
    assert prompt_text(Profile.default()) in generator.system_prompt()
