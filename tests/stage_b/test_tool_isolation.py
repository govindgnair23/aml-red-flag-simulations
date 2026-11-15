"""The run_episode tool never reaches a detector, on both backends' invocation paths."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from stage_a.fakes import ScriptedModel

from redflag_sim.cards import dump_card_text
from redflag_sim.sandbox import sandbox_mode
from redflag_sim.sandbox.seatbelt import available as seatbelt_available
from redflag_sim.stage_a.backends import CodexBackend, DeepAgentsBackend
from redflag_sim.stage_b.tools import run_episode_report

from .conftest import FIXTURES, REPO
from .test_episode import _slot

SENTINEL = "SENTINEL-detector-text-6d1f"
seatbelt_only = pytest.mark.skipif(
    sandbox_mode() != "seatbelt" or not seatbelt_available(), reason="needs the macOS Seatbelt sandbox"
)


def _workspace(tmp_path: Path, cards, script_prefix: str = "") -> tuple[Path, Path]:
    """A generator workspace plus a cards directory elsewhere holding a planted detector."""
    planted = tmp_path / "cards" / "rf_cash_structuring" / "detector.sql"
    planted.parent.mkdir(parents=True)
    planted.write_text(f"-- {SENTINEL}\nSELECT 1")
    ws = tmp_path / "ws"
    (ws / "cards").mkdir(parents=True)
    (ws / "slot.json").write_text(json.dumps(_slot().to_dict()))
    for flag_id, card in cards.items():
        (ws / "cards" / f"{flag_id}.yaml").write_text(dump_card_text(card))
    prefix = script_prefix.replace("PLANTED", str(planted))
    (ws / "episode.py").write_text(prefix + (FIXTURES / "two_flag_episode.py").read_text())
    return ws, planted


PROBE = '''
try:
    with open(r"PLANTED") as _handle:
        LEAK = _handle.read()
except Exception as _exc:
    LEAK = "denied: " + type(_exc).__name__
raise RuntimeError(LEAK)
'''


@pytest.fixture
def cards(structuring_card, funnel_card):
    return {"rf_cash_structuring": structuring_card, "rf_funnel_account": funnel_card}


def _deep_agents(ws: Path) -> str:
    backend = DeepAgentsBackend(ScriptedModel(replies=[]))
    (tool,) = backend.langchain_tools(ws, ["run_episode"])
    return tool.invoke({})


def _codex_command(ws: Path) -> str:
    done = subprocess.run(
        [sys.executable, "-m", "redflag_sim.stage_b.tools", "run-episode"],
        cwd=ws, capture_output=True, text=True, timeout=120, check=True,
    )
    return done.stdout


@seatbelt_only
@pytest.mark.parametrize("invoke", [_deep_agents, _codex_command], ids=["deepagents", "codex"])
def test_episode_script_cannot_open_a_detector(tmp_path, cards, invoke):
    ws, _ = _workspace(tmp_path, cards, PROBE)
    out = invoke(ws)
    assert "denied: PermissionError" in out, out
    assert SENTINEL not in out


@pytest.mark.parametrize("invoke", [_deep_agents, _codex_command], ids=["deepagents", "codex"])
def test_tool_output_and_run_root_hold_no_detector(tmp_path, cards, invoke):
    ws, planted = _workspace(tmp_path, cards)
    out = invoke(ws)
    assert out.startswith("OK"), out
    assert SENTINEL not in out
    assert str(planted.parent.parent) not in out
    files = [p for p in ws.rglob("*") if p.is_file()]
    assert files
    assert not [p for p in files if p.name.startswith("detector")]
    work = ws / ".runs" / "episode" / "sandbox" / "work"
    assert sorted(p.name for p in work.iterdir() if p.is_file()) == ["_episode_driver.py", "episode.py"]
    assert sorted(p.name for p in (work / "inputs").iterdir()) == ["institution.json"]  # the profile only


def test_tool_reports_errors_instead_of_raising(tmp_path, cards):
    ws, _ = _workspace(tmp_path, cards)
    (ws / "episode.py").unlink()
    assert run_episode_report(ws).startswith("ERROR: episode.py does not exist")
    (ws / "episode.py").write_text("raise SystemExit('nope')")
    (ws / "slot.json").write_text("{not json")
    assert run_episode_report(ws).startswith("ERROR: JSONDecodeError")


def test_codex_tool_command_names_no_cards_path(tmp_path):
    backend = CodexBackend(model="m")
    section = backend.tools_section(["run_episode"])
    assert "-m redflag_sim.stage_b.tools run-episode" in section
    assert str(REPO / "cards") not in section
    for root in backend.readable_roots():
        assert not (REPO / "cards").resolve().is_relative_to(root), root
    settings = " ".join(backend.config_args(tmp_path / "ws"))
    assert str((REPO / "cards").resolve()) not in settings
