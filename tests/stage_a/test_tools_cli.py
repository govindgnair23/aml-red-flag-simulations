from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from redflag_sim.cards import dump_card_text, load_card
from redflag_sim.stage_a.tools import check_detector_report, run_example_report

from .test_pipeline_offline import CORRECT_SQL, EXAMPLES

REPO = Path(__file__).resolve().parents[2]
CARD = load_card(REPO / "cards" / "rf_cash_structuring")


def _workspace(tmp_path: Path) -> Path:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "card.yaml").write_text(dump_card_text(CARD))
    return workspace


def _cli(workspace: Path, *args: str) -> str:
    done = subprocess.run(
        [sys.executable, "-m", "redflag_sim.stage_a.tools", *args],
        cwd=workspace, capture_output=True, text=True, check=True,
    )
    return done.stdout


def test_run_example_cli_reports_outcome(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    (workspace / "examples").mkdir()
    (workspace / "examples" / "positive.py").write_text(EXAMPLES["positive"])

    out = _cli(workspace, "run-example", "positive")

    assert out.startswith("OK positive.py: EXPECTED='fire'")
    assert (workspace / ".runs" / "positive").is_dir()


def test_run_example_reports_missing_script(tmp_path: Path) -> None:
    assert run_example_report(_workspace(tmp_path), "near_miss_c9").startswith("ERROR: examples/near_miss_c9.py does not exist")


def test_check_detector_cli(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    assert "ERROR: no detector.sql" in check_detector_report(workspace)

    (workspace / "detector.sql").write_text("SELEC broken")
    assert "ERROR running detector.sql" in _cli(workspace, "check-detector")

    (workspace / "detector.sql").write_text(CORRECT_SQL)
    assert _cli(workspace, "check-detector").startswith("OK: detector.sql ran; 0 hit(s)")
    # Scratch space stays inside the workspace (Codex's sandbox denies writes elsewhere).
    assert not any((workspace / ".scratch").iterdir())
