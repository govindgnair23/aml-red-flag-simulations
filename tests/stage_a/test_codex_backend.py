"""Backend selection, and the opt-in Codex backend with a fake `codex` executable (no model calls)."""

from __future__ import annotations

import json
import os
import stat
import sys
import tomllib
from functools import partial
from pathlib import Path

import pytest

from redflag_sim.cards import load_card
from redflag_sim.stage_a.backends import (
    BackendError,
    CodexBackend,
    DeepAgentsBackend,
    backend_name,
    make_backend,
)
from redflag_sim.stage_a.pipeline import run_stage_a as _run_stage_a

from .fakes import ScriptedModel
from .test_pipeline_offline import CORRECT_SQL, EXAMPLES, _card_copy

FAKE = Path(__file__).with_name("fake_codex.py")
# These fixtures' positives are not parameterized; the sweep is tested in test_sweep*.py.
run_stage_a = partial(_run_stage_a, sweep=False)


@pytest.fixture
def fake_codex(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Install a fake `codex` on PATH; returns (set_plan, read_log)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    codex = bin_dir / "codex"
    codex.write_text(f"#!/bin/sh\nexec {sys.executable} {FAKE} \"$@\"\n")
    codex.chmod(codex.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_CODEX_LOG", str(tmp_path / "codex_log.json"))
    monkeypatch.setenv("FAKE_CODEX_PLAN", str(tmp_path / "codex_plan.json"))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")
    monkeypatch.setenv("REDFLAG_SIM_MODEL", "openai:gpt-test")
    monkeypatch.setenv("REDFLAG_SIM_BACKEND", "codex")

    def set_plan(sessions: list) -> None:
        (tmp_path / "codex_plan.json").write_text(json.dumps(sessions))

    def read_log() -> list[dict]:
        path = tmp_path / "codex_log.json"
        return json.loads(path.read_text()) if path.exists() else []

    return set_plan, read_log


def _config(argv: list[str]) -> dict[str, str]:
    values = [argv[i + 1] for i, a in enumerate(argv) if a == "-c"]
    return dict(v.split("=", 1) for v in values)


def test_default_backend_is_deep_agents(fake_codex, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("REDFLAG_SIM_BACKEND", raising=False)

    assert backend_name() == "deepagents"
    assert isinstance(make_backend(), DeepAgentsBackend)


def test_codex_backend_selected_by_env(fake_codex) -> None:
    backend = make_backend()

    assert isinstance(backend, CodexBackend)
    assert backend.model == "gpt-test"


def test_codex_backend_rejects_non_openai_models(fake_codex, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REDFLAG_SIM_MODEL", "anthropic:claude-test")

    with pytest.raises(BackendError, match="OpenAI models only"):
        make_backend()


def test_unknown_backend_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(BackendError, match="unknown backend"):
        make_backend("anthropic")


def test_missing_codex_cli_is_reported(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))

    with pytest.raises(BackendError, match="codex CLI"):
        make_backend("codex")


def test_codex_call_is_sandboxed_and_keyless(fake_codex, tmp_path: Path) -> None:
    set_plan, read_log = fake_codex
    set_plan([[{"write": ["notes.txt", "hi"]}, {"reply": "all done"}]])
    workspace = tmp_path / "ws"
    workspace.mkdir()

    reply = make_backend().run(
        system_prompt="SYSTEM PROMPT", message="THE TASK", workspace=workspace, tools=["check_detector"]
    )

    assert reply == "all done"
    (call,) = read_log()
    argv = call["argv"]
    assert argv[:3] == ["exec", "-m", "gpt-test"]
    assert argv[argv.index("-C") + 1] == str(workspace.resolve())
    for flag in ("--ephemeral", "--ignore-user-config", "--skip-git-repo-check"):
        assert flag in argv
    assert not call["has_openai_key"]
    assert "SYSTEM PROMPT" in call["stdin"] and "THE TASK" in call["stdin"]
    assert "redflag_sim.stage_a.tools check-detector" in call["stdin"]
    assert "run-example" not in call["stdin"]

    config = _config(argv)
    assert config["default_permissions"] == '"redflag_author"'
    assert config["permissions.redflag_author.network.enabled"] == "false"
    filesystem = tomllib.loads("t = " + config["permissions.redflag_author.filesystem"])["t"]
    assert filesystem[str(Path.home().resolve())] == "deny"
    assert filesystem[str(workspace.resolve())] == "write"
    assert set(filesystem.values()) <= {"deny", "read", "write"}


def test_codex_failure_raises(fake_codex, tmp_path: Path) -> None:
    set_plan, _ = fake_codex
    set_plan([[{"exit": 3}]])
    workspace = tmp_path / "ws"
    workspace.mkdir()

    with pytest.raises(BackendError, match="exited with 3"):
        make_backend().run(system_prompt="s", message="m", workspace=workspace, tools=[])


def test_pipeline_runs_end_to_end_on_codex(fake_codex, tmp_path: Path) -> None:
    set_plan, read_log = fake_codex
    example_session = [{"write": [f"examples/{n}.py", src]} for n, src in EXAMPLES.items()]
    example_session += [{"tool": ["run-example", "positive"]}, {"reply": "examples written"}]
    detector_session = [{"write": ["detector.sql", CORRECT_SQL]}, {"tool": ["check-detector"]}, {"reply": "ok"}]
    set_plan([example_session, detector_session])
    card_dir = _card_copy(tmp_path)

    result = run_stage_a(card_dir, work_dir=tmp_path / "work")

    assert result.passed, (result.examples.problems, [a.failures for a in result.attempts])
    example_call, detector_call = read_log()
    assert "OK positive.py: EXPECTED='fire'" in example_call["tool_output"][0]
    assert "OK: detector.sql ran" in detector_call["tool_output"][0]
    assert "SpreadDeposits" not in detector_call["stdin"]
    assert "codex:gpt-test" in (card_dir / "review.md").read_text()
    assert load_card(card_dir).status == "conditions_approved"


def test_codex_failure_leaves_card_untouched(fake_codex, tmp_path: Path) -> None:
    set_plan, _ = fake_codex
    set_plan([[{"exit": 1}]])
    card_dir = _card_copy(tmp_path)
    before = {p.name: p.read_bytes() for p in card_dir.rglob("*") if p.is_file()}

    with pytest.raises(BackendError):
        run_stage_a(card_dir, work_dir=tmp_path / "work")

    assert {p.name: p.read_bytes() for p in card_dir.rglob("*") if p.is_file()} == before


def test_explicit_backend_argument_overrides_env(fake_codex, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("REDFLAG_SIM_BACKEND", "deepagents")
    set_plan, read_log = fake_codex
    set_plan([[{"exit": 2}]])

    with pytest.raises(BackendError):
        run_stage_a(_card_copy(tmp_path), work_dir=tmp_path / "work", backend="codex")
    assert len(read_log()) == 1


def test_scripted_chat_model_still_runs_as_deep_agent(tmp_path: Path) -> None:
    from langchain_core.messages import AIMessage

    model = ScriptedModel(replies=[AIMessage(content="done")])

    result = run_stage_a(
        _card_copy(tmp_path), example_model=model, detector_model=ScriptedModel(replies=[]),
        work_dir=tmp_path / "work",
    )

    assert result.examples.problems  # nothing was written
    assert result.model.startswith("deepagents:")


def test_codex_tools_get_the_active_profile_inside_the_workspace(fake_codex, tmp_path: Path, monkeypatch) -> None:
    """Codex's sandbox can't read the app home, so the profile is copied next to the author's files."""
    from redflag_sim.institution_runtime import INSTITUTION_ENV
    from redflag_sim.world.institution import Profile, load_profile, save_profile

    data = Profile.default().to_dict()
    data["offered"] = [c for c in data["offered"] if c != "WIRE_OUT"]
    outside = tmp_path / "home" / "institution.yaml"
    save_profile(Profile.from_dict(data), outside)
    monkeypatch.setenv(INSTITUTION_ENV, str(outside))
    set_plan, read_log = fake_codex
    set_plan([[{"reply": "ok"}]])
    workspace = tmp_path / "ws"
    workspace.mkdir()

    make_backend().run(system_prompt="S", message="T", workspace=workspace, tools=["run_example"])

    (call,) = read_log()
    copy = Path(call["institution_env"])
    assert copy.parent == workspace.resolve()
    assert load_profile(copy) == Profile.from_dict(data)


def test_codex_detector_author_gets_no_profile_copy(fake_codex, tmp_path: Path, monkeypatch) -> None:
    """The detector author must never see the institution profile (R76), on Codex too."""
    from redflag_sim.institution_runtime import INSTITUTION_ENV
    from redflag_sim.stage_a.tools import ensure_background
    from redflag_sim.world.institution import Profile, save_profile

    outside = tmp_path / "home" / "institution.yaml"
    save_profile(Profile.default(), outside)
    monkeypatch.setenv(INSTITUTION_ENV, str(outside))
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "detector.sql").write_text("SELECT 1 WHERE FALSE")
    ensure_background(workspace)  # the parent builds the background before the author runs
    set_plan, read_log = fake_codex
    set_plan([[{"tool": ["check-detector"]}, {"reply": "ok"}]])

    make_backend().run(system_prompt="S", message="T", workspace=workspace, tools=["check_detector"])

    (call,) = read_log()
    assert call["institution_env"] is None
    assert not list(workspace.glob("*institution*"))
    assert "institution" not in call["tool_output"][0].lower()
