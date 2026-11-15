"""Edge questions and how answers change the card."""

from __future__ import annotations

from pathlib import Path

import pytest

from redflag_sim.cards import CardError, load_card
from redflag_sim.stage_a.oracle import expected_verdict
from redflag_sim.stage_a.pipeline import run_stage_a
from redflag_sim.stage_a.questions import (
    EdgeQuestion,
    answer_edge,
    answer_scenario,
    exclude_edge,
    load_user_examples,
    save_user_example,
    unresolved,
)

from .conftest import correct_author, structuring_card_copy
from .fakes import ScriptedModel


@pytest.fixture(scope="module")
def question(structuring_run) -> EdgeQuestion:
    _, result = structuring_run
    assert [q.ref for q in result.questions] == ["c4.max_days"]
    return result.questions[0]


def test_edge_question_uses_concrete_times(question) -> None:
    assert "Monday at 17:00" in question.text and "Saturday at 08:00" in question.text
    assert "6 calendar days" in question.text and "only 4 days and 15 hours apart" in question.text
    assert "within 5 days?" in question.text
    assert "111 hours" not in question.text  # R66: hours only below a day
    assert question.yes_semantics == "rolling_hours" and question.no_semantics == "calendar_days"
    assert EdgeQuestion.from_dict(question.to_dict()) == question


def test_yes_sets_rolling_hours_and_bumps_version(structuring_run, question) -> None:
    _, result = structuring_run

    effect = answer_edge(result.card, question, "yes")

    p = effect.card.param("c4.max_days")
    assert (p.semantics, p.confirmed) == ("rolling_hours", True)
    assert effect.card.version == result.card.version + 1
    assert effect.rerun and not effect.blocking
    assert effect.record["answer"] == "yes"


def test_no_confirms_calendar_days_and_settles_the_boundary(structuring_run, question) -> None:
    _, result = structuring_run
    outcome = next(o for o in result.sweep.questions if o.variant.name == question.id.split("@")[1])

    effect = answer_edge(result.card, question, "no")

    assert effect.card.param("c4.max_days").confirmed and effect.rerun
    assert expected_verdict(result.card, outcome.realized).ambiguous == ("c4.max_days",)
    assert expected_verdict(effect.card, outcome.realized).ambiguous == ()


def test_not_sure_blocks_until_answered_or_excluded(structuring_run, question) -> None:
    _, result = structuring_run
    card = result.card

    not_sure = answer_edge(card, question, "not_sure")
    assert not_sure.blocking and not_sure.card is card
    assert unresolved([question], [not_sure.record]) == [question]

    excluded = exclude_edge(card, question)  # 6 days already lies outside window_days [1, 5]
    assert excluded.record["answer"] == "excluded" and excluded.record["range"] == [1, 5]
    assert unresolved([question], [not_sure.record, excluded.record]) == []

    answered = answer_edge(card, question, "yes")
    assert unresolved([question], [not_sure.record, answered.record]) == []


def test_narrowing_changes_the_range_and_bumps_version(structuring_run, question) -> None:
    _, result = structuring_run

    effect = exclude_edge(result.card, question, (1, 4))

    assert effect.card.dimension("window_days").range == (1, 4)
    assert effect.card.version == result.card.version + 1 and effect.rerun
    with pytest.raises(CardError, match="inside"):
        exclude_edge(result.card, question, (1, 9))


def test_scenario_answers(structuring_run) -> None:
    _, result = structuring_run
    card, scenario = result.card, result.scenarios[1]

    assert answer_scenario(card, scenario, "agree").card is card
    assert answer_scenario(card, scenario, "not_sure").blocking
    with pytest.raises(ValueError, match="wrong_part"):
        answer_scenario(card, scenario, "disagree")
    param = answer_scenario(card, scenario, "disagree", wrong_part="parameter", ref="c3.min_count", value=4)
    assert param.card.param("c3.min_count").value == 4 and param.rerun
    verdict = answer_scenario(card, scenario, "disagree", wrong_part="verdict")
    assert verdict.user_example["expected"] != scenario.expected
    assert verdict.card.version == card.version + 1


def test_user_example_is_replayed_and_its_verdict_enforced(tmp_path: Path) -> None:
    card_dir = structuring_card_copy(tmp_path)
    # The user says a burst of $9,999.99 deposits should NOT be flagged; the card says it should.
    save_user_example(card_dir, {"settings": {"deposit_amount": 9999.99}, "expected": "silent"})
    assert [name for name, _ in load_user_examples(card_dir)] == ["user_1"]

    result = run_stage_a(card_dir, example_model=ScriptedModel(replies=[]), detector_model=correct_author(),
                         reuse_examples=True, work_dir=tmp_path / "work", detector_attempts=1)

    assert not result.passed
    failures = result.attempts[-1].sweep.detector_failures
    assert [o.variant.purpose for o in failures] == ["user example"]
    assert failures[0].expected == "silent" and failures[0].actual == "fired"
    assert load_card(card_dir).status == "needs_attention"


def test_user_examples_never_overwrite_and_replay_in_number_order(tmp_path: Path) -> None:
    card_dir = tmp_path / "card"
    for i in range(1, 12):
        save_user_example(card_dir, {"settings": {"n_deposits": i}, "expected": "fire"})
    (card_dir / "examples" / "user_1.json").unlink()

    path = save_user_example(card_dir, {"settings": {"n_deposits": 99}, "expected": "silent"})

    assert path.name == "user_12.json"
    names = [name for name, _ in load_user_examples(card_dir)]
    assert names == [f"user_{i}" for i in range(2, 13)]
