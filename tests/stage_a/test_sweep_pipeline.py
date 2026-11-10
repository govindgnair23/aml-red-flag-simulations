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


def test_check_failures_go_back_to_the_author_without_data(tmp_path: Path) -> None:
    card_dir = _card(tmp_path)
    correct = (FIXTURES / "structuring_calendar.sql").read_text()
    over_citing = correct.replace(
        "list(DISTINCT q.txn_id ORDER BY q.txn_id) AS txn_ids",
        "list_concat(list(DISTINCT q.txn_id ORDER BY q.txn_id), "
        "[(SELECT min(txn_id) FROM transactions WHERE code = 'CARD_PURCHASE')]) AS txn_ids",
    )
    assert over_citing != correct
    detector = ScriptedModel(replies=[
        write("/detector.sql", over_citing, "w1"),
        AIMessage(content="done"),
        call("edit_file", {"file_path": "/detector.sql", "old_string": over_citing, "new_string": correct}, "e1"),
    ])

    result = run_stage_a(card_dir, example_model=ScriptedModel(replies=[]), detector_model=detector,
                         reuse_examples=True, work_dir=tmp_path / "work")

    first, second = result.attempts
    assert not first.failures and not first.ok
    assert [c.name for c in first.checks if not c.passed] == ["over_citation"]
    assert second.ok and result.passed
    told = detector.seen_text()
    assert "do not make the red flag true" in told
    cited = {t for o in first.outcomes for hit in o.result.hits for t in hit.txn_ids}
    assert cited and not any(t in told for t in cited)


def test_app_managed_runs_leave_the_status_to_the_app(tmp_path: Path) -> None:
    from redflag_sim.cards import load_card, set_status

    card_dir = _card(tmp_path)
    set_status(card_dir, "behavior_review")  # e.g. left behind by a crash after the files were installed
    detector = ScriptedModel(replies=[write("/detector.sql", (FIXTURES / "structuring_calendar.sql").read_text(), "w1")])

    result = run_stage_a(card_dir, example_model=ScriptedModel(replies=[]), detector_model=detector,
                         reuse_examples=True, work_dir=tmp_path / "work", app_managed=True)

    assert result.passed
    assert load_card(card_dir).status == "behavior_review"  # untouched: the app writes status itself
    assert (card_dir / "review.md").is_file()
