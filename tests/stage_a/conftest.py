"""Shared offline Stage A runs (scripted detector author, hand-written parameterized positive)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

from redflag_sim.stage_a.pipeline import run_stage_a

from .fakes import ScriptedModel, call, write

REPO = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).with_name("fixtures")


def structuring_card_copy(root: Path) -> Path:
    card_dir = root / "rf_cash_structuring"
    shutil.copytree(REPO / "cards" / "rf_cash_structuring", card_dir)
    shutil.copyfile(FIXTURES / "structuring_positive.py", card_dir / "examples" / "positive.py")
    return card_dir


def lte_then_fixed() -> ScriptedModel:
    """A detector author whose first detector has the planted <= mistake, fixed on attempt 2."""
    return ScriptedModel(replies=[
        write("/detector.sql", (FIXTURES / "structuring_lte.sql").read_text(), "w1"),
        AIMessage(content="done"),
        call("edit_file", {"file_path": "/detector.sql", "old_string": "t.amount <= 10000",
                           "new_string": "t.amount < 10000"}, "e1"),
    ])


def correct_author() -> ScriptedModel:
    return ScriptedModel(replies=[write("/detector.sql", (FIXTURES / "structuring_calendar.sql").read_text(), "w1")])


@pytest.fixture(scope="session")
def structuring_run(tmp_path_factory):
    root = tmp_path_factory.mktemp("structuring_run")
    card_dir = structuring_card_copy(root)
    result = run_stage_a(card_dir, example_model=ScriptedModel(replies=[]), detector_model=lte_then_fixed(),
                         reuse_examples=True, work_dir=root / "work")
    assert result.passed
    return card_dir, result
