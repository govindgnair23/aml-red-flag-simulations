"""The sweep inside run_stage_a: variant failures go back to the detector author by parameter."""

from __future__ import annotations

import shutil
from pathlib import Path

from langchain_core.messages import AIMessage

from redflag_sim.stage_a.pipeline import run_stage_a

from .fakes import ScriptedModel, call, write

REPO = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).with_name("fixtures")


def _card(tmp_path: Path, positive: Path = FIXTURES / "structuring_positive.py") -> Path:
    card_dir = tmp_path / "rf_cash_structuring"
    shutil.copytree(REPO / "cards" / "rf_cash_structuring", card_dir)
    shutil.copyfile(positive, card_dir / "examples" / "positive.py")
    return card_dir


def test_sweep_failure_is_reported_by_parameter_and_fixed(tmp_path: Path) -> None:
    card_dir = _card(tmp_path)
    lte = (FIXTURES / "structuring_lte.sql").read_text()
    detector = ScriptedModel(replies=[
        write("/detector.sql", lte, "w1"),
        AIMessage(content="done"),
        call("edit_file", {"file_path": "/detector.sql", "old_string": "t.amount <= 10000",
                           "new_string": "t.amount < 10000"}, "e1"),
    ])

    result = run_stage_a(
        card_dir, example_model=ScriptedModel(replies=[]), detector_model=detector,
        reuse_examples=True, work_dir=tmp_path / "work",
    )

    assert result.passed, [a.sweep.summary() if a.sweep else a.failures for a in result.attempts]
    first, second = result.attempts
    assert not first.failures  # every single-condition example passed
    assert [o.variant.settings for o in first.sweep.detector_failures] == [{"deposit_amount": 10000}]
    assert second.sweep.passed
    told = detector.seen_text()
    assert "c2.ctr_threshold" in told and "deposit_amount=10000" in told
    evidence_ids = {t for o in first.sweep.outcomes for t in o.vrun.run.evidence_txn_ids}
    assert evidence_ids and not any(t in told for t in evidence_ids)
    review = (card_dir / "review.md").read_text()
    assert "## Variant sweep" in review and "edge question: c4.max_days" in review
    assert len(result.sweep.outcomes) >= 20


def test_non_parameterized_positive_is_an_example_problem(tmp_path: Path) -> None:
    card_dir = _card(tmp_path, REPO / "cards" / "rf_cash_structuring" / "examples" / "positive.py")

    result = run_stage_a(
        card_dir, example_model=ScriptedModel(replies=[]), detector_model=ScriptedModel(replies=[]),
        reuse_examples=True, work_dir=tmp_path / "work", example_attempts=1,
    )

    assert not result.passed
    assert any("must be parameterized" in p for p in result.examples.problems)
    assert result.attempts == []
