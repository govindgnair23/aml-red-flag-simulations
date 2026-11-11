"""Offline Stage A pipeline tests with scripted models and hand-written examples."""

from __future__ import annotations

import shutil
from functools import partial
from itertools import pairwise
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

from redflag_sim.cards import load_card, set_status
from redflag_sim.stage_a.pipeline import StageAError
from redflag_sim.stage_a.pipeline import run_stage_a as _run_stage_a

from .fakes import ScriptedModel, call, write

REPO = Path(__file__).resolve().parents[2]
# These fixtures' positives are not parameterized; the sweep is tested in test_sweep*.py.
run_stage_a = partial(_run_stage_a, sweep=False)

_HEADER = '''
from datetime import date, timedelta

from redflag_sim.world import Uniform, World
from redflag_sim.world.rules import CashDeposits, Payments

SEED = 4242


def _base():
    world = World(seed=SEED)
    maria = world.add_customer(occupation="nurse", onboarded="2025-01-01")
    world.open_account(maria, opened="2025-01-02", opening_balance=3_000)
    world.apply_normal_model(maria, start="2025-03-01", end="2025-06-30")
    return world, maria
'''


def _example(expected: str, breaks: str | None, intervention: str, extra: str = "") -> str:
    return (
        f"{_HEADER}\n{extra}\n"
        f"EXPECTED = {expected!r}\nBREAKS = {breaks!r}\nDESCRIPTION = 'test fixture'\n\n\n"
        f"def build():\n    world, maria = _base()\n    {intervention}\n    return world\n"
    )


_SPREAD_RULE = '''
class SpreadDeposits:
    name = "spread_deposits"

    def propose(self, ctx):
        return [
            ctx.post(f"dep{i}", ctx.account, "credit", "CASH_DEPOSIT", 9_400 + 50 * i,
                     ctx.time_on(f"dep{i}/time", ctx.start + timedelta(days=4 * i), 10, 15))
            for i in range(4)
        ]
'''

_WINDOW = 'window=("2025-05-05", "2025-05-09")'
EXAMPLES = {
    "positive": _example(
        "fire", None,
        f'world.intervene(maria, {_WINDOW}, replace="cash_deposits", '
        'rule=CashDeposits(count=4, amount=Uniform(9_000, 9_900)), evidence="rf_cash_structuring")',
    ),
    "near_miss_c1": _example(
        "silent", "c1",
        f'world.intervene(maria, {_WINDOW}, rule=Payments(name="wires", code="WIRE_IN", count=4, '
        'amount=Uniform(9_000, 9_900)), evidence="rf_cash_structuring")',
    ),
    "near_miss_c2": _example(
        "silent", "c2",
        f'world.intervene(maria, {_WINDOW}, replace="cash_deposits", '
        'rule=CashDeposits(count=4, amount=Uniform(4_000, 6_000)), evidence="rf_cash_structuring")',
    ),
    "near_miss_c3": _example(
        "silent", "c3",
        f'world.intervene(maria, {_WINDOW}, replace="cash_deposits", '
        'rule=CashDeposits(count=2, amount=Uniform(9_000, 9_900)), evidence="rf_cash_structuring")',
    ),
    "near_miss_c4": _example(
        "silent", "c4",
        'world.intervene(maria, window=("2025-05-05", "2025-05-17"), replace="cash_deposits", '
        'rule=SpreadDeposits(), evidence="rf_cash_structuring")',
        extra=_SPREAD_RULE,
    ),
}

IGNORES_WINDOW_SQL = """
WITH d AS (
    SELECT t.txn_id, t.account_id, a.customer_id, t.ts
    FROM transactions t JOIN accounts a USING (account_id)
    WHERE t.code = 'CASH_DEPOSIT' AND t.amount >= 8000 AND t.amount < 10000
)
SELECT [customer_id] AS customer_ids, list(DISTINCT account_id) AS account_ids,
       list(txn_id) AS txn_ids, min(ts) AS window_start, max(ts) AS window_end,
       'many sub-threshold cash deposits' AS explanation
FROM d GROUP BY customer_id HAVING count(*) >= 3
"""

CORRECT_SQL = """
WITH d AS (
    SELECT t.txn_id, t.account_id, a.customer_id, t.ts
    FROM transactions t JOIN accounts a USING (account_id)
    WHERE t.code = 'CASH_DEPOSIT' AND t.amount >= 8000 AND t.amount < 10000
), w AS (
    SELECT d1.customer_id, d1.ts AS window_start, max(d2.ts) AS window_end,
           list(d2.txn_id) AS txn_ids, list(DISTINCT d2.account_id) AS account_ids, count(*) AS n
    FROM d d1 JOIN d d2
      ON d1.customer_id = d2.customer_id AND d2.ts >= d1.ts AND d2.ts < d1.ts + INTERVAL 5 DAY
    GROUP BY d1.customer_id, d1.ts
)
SELECT [customer_id] AS customer_ids, account_ids, txn_ids, window_start, window_end,
       'sub-threshold cash deposits within 5 days' AS explanation
FROM w WHERE n >= 3
"""


def _card_copy(tmp_path: Path, status: str = "conditions_approved") -> Path:
    """A copy of the repo card with a known status (the repo card's status changes on sign-off)."""
    card_dir = tmp_path / "cards" / "rf_cash_structuring"
    card_dir.mkdir(parents=True)
    shutil.copyfile(REPO / "cards" / "rf_cash_structuring" / "card.yaml", card_dir / "card.yaml")
    set_status(card_dir, status)
    return card_dir


def _example_author() -> ScriptedModel:
    calls = [write(f"/examples/{name}.py", source, f"e{i}") for i, (name, source) in enumerate(EXAMPLES.items())]
    return ScriptedModel(replies=[*calls, AIMessage(content="examples written")])


def _detector_author(*sqls: str) -> ScriptedModel:
    """Writes the first detector, then edits it in place (write_file refuses to overwrite)."""
    replies: list[AIMessage] = [write("/detector.sql", sqls[0], "d0"), AIMessage(content="attempt 1")]
    for i, (previous, sql) in enumerate(pairwise(sqls), start=1):
        replies += [
            call("edit_file", {"file_path": "/detector.sql", "old_string": previous, "new_string": sql}, f"d{i}"),
            AIMessage(content=f"attempt {i + 1}"),
        ]
    return ScriptedModel(replies=replies)


def test_window_ignoring_detector_fails_c4_and_is_fixed_on_next_attempt(tmp_path: Path) -> None:
    card_dir = _card_copy(tmp_path)
    detector_model = _detector_author(IGNORES_WINDOW_SQL, CORRECT_SQL)

    result = run_stage_a(
        card_dir,
        example_model=_example_author(),
        detector_model=detector_model,
        work_dir=tmp_path / "work",
        model_label="scripted",
    )

    assert not result.examples.problems, result.examples.problems
    first, second = result.attempts
    assert [o.run.name for o in first.failures] == ["near_miss_c4"]
    assert not second.failures
    assert result.passed

    second_attempt_input = "\n".join(str(m.content) for m in detector_model.received[2])
    assert "near_miss_c4" in second_attempt_input
    assert "breaks c4" in second_attempt_input
    assert "expected silent, got fired" in second_attempt_input

    review = (card_dir / "review.md").read_text()
    assert "| near_miss_c4 | c4 | - | silent | silent |" in review
    # near_miss_c2 changes only the four deposit amounts, inside the 2025-05-05..09 window.
    assert "| near_miss_c2 | 0 | 0 | 4 | 2025-05-0" in review
    # The detector author never sees example source, only verdicts.
    seen = detector_model.seen_text()
    assert "SpreadDeposits" not in seen
    assert "SEED = 4242" not in seen
    assert "Attempt 1: failures: near_miss_c4 (fired)" in review
    assert "Near-miss differences" in review
    assert (card_dir / "detector.sql").read_text().strip() == CORRECT_SQL.strip()
    assert sorted(p.name for p in (card_dir / "examples").glob("*.py")) == sorted(f"{n}.py" for n in EXAMPLES)
    assert load_card(card_dir).status == "conditions_approved"


def test_loop_stops_after_k_attempts_and_marks_needs_attention(tmp_path: Path) -> None:
    card_dir = _card_copy(tmp_path)

    result = run_stage_a(
        card_dir,
        example_model=_example_author(),
        detector_model=_detector_author(IGNORES_WINDOW_SQL, IGNORES_WINDOW_SQL, IGNORES_WINDOW_SQL, CORRECT_SQL),
        work_dir=tmp_path / "work",
        detector_attempts=3,
    )

    assert len(result.attempts) == 3
    assert not result.passed
    assert load_card(card_dir).status == "needs_attention"
    assert "NEEDS ATTENTION" in (card_dir / "review.md").read_text()


def test_reuse_examples_skips_example_author(tmp_path: Path) -> None:
    card_dir = _card_copy(tmp_path)
    (card_dir / "examples").mkdir()
    for name, source in EXAMPLES.items():
        (card_dir / "examples" / f"{name}.py").write_text(source)

    example_model = ScriptedModel(replies=[])
    result = run_stage_a(
        card_dir,
        example_model=example_model,
        detector_model=_detector_author(CORRECT_SQL),
        work_dir=tmp_path / "work",
        reuse_examples=True,
    )

    assert result.passed
    assert len(result.attempts) == 1
    assert example_model.received == []


def test_draft_card_is_refused(tmp_path: Path) -> None:
    card_dir = _card_copy(tmp_path, status="draft")

    with pytest.raises(StageAError, match="draft"):
        run_stage_a(card_dir, example_model=ScriptedModel(replies=[]), detector_model=ScriptedModel(replies=[]))


UNCITED_SQL = CORRECT_SQL.replace("list(d2.txn_id) AS txn_ids", "[min(d2.txn_id)] AS txn_ids")


def test_firing_without_citing_evidence_fails_the_positive(tmp_path: Path) -> None:
    card_dir = _card_copy(tmp_path)
    detector_model = _detector_author(UNCITED_SQL, CORRECT_SQL)

    result = run_stage_a(
        card_dir, example_model=_example_author(), detector_model=detector_model,
        work_dir=tmp_path / "work",
    )

    first = result.attempts[0]
    assert [(o.run.name, o.actual) for o in first.failures] == [("positive", "fired without citing evidence")]
    second_input = "\n".join(str(m.content) for m in detector_model.received[2])
    assert "did not include all the transactions" in second_input
    assert result.passed


def test_example_problems_skip_detector_and_keep_card_files(tmp_path: Path) -> None:
    card_dir = _card_copy(tmp_path)
    (card_dir / "examples").mkdir()
    (card_dir / "examples" / "positive.py").write_text("# previous example\n")
    (card_dir / "detector.sql").write_text("-- previous detector\n")
    broken = ScriptedModel(replies=[write("/examples/positive.py", "raise SystemExit(3)\n", "e0"),
                                    AIMessage(content="done"), AIMessage(content="still done")])
    detector_model = ScriptedModel(replies=[])

    result = run_stage_a(
        card_dir, example_model=broken, detector_model=detector_model,
        work_dir=tmp_path / "work", example_attempts=2,
    )

    assert result.examples.problems
    assert result.attempts == []
    assert detector_model.received == []
    assert (card_dir / "examples" / "positive.py").read_text() == "# previous example\n"
    assert (card_dir / "detector.sql").read_text() == "-- previous detector\n"
    assert load_card(card_dir).status == "needs_attention"
    review = (card_dir / "review.md").read_text()
    assert "## Example problems" in review
    # Second example attempt got the first attempt's problems as feedback.
    second_call = "\n".join(str(m.content) for m in broken.received[-1])
    assert "near_miss_c1.py is missing" in second_call


def test_missing_detector_counts_as_a_failed_attempt(tmp_path: Path) -> None:
    card_dir = _card_copy(tmp_path)
    detector_model = ScriptedModel(replies=[
        write("/detector.py", "def detect(con):\n    return []\n", "p0"), AIMessage(content="wrote python"),
        write("/detector.sql", CORRECT_SQL, "d1"), AIMessage(content="wrote sql"),
    ])

    result = run_stage_a(
        card_dir, example_model=_example_author(), detector_model=detector_model,
        work_dir=tmp_path / "work",
    )

    first, second = result.attempts
    assert first.detector is None and "SQL detectors only" in first.error
    assert second.ok
    second_input = "\n".join(str(m.content) for m in detector_model.received[2])
    assert "Problems with your last attempt" in second_input
    assert not (tmp_path / "work" / "detector_ws" / "detector.py").exists()
    assert result.passed


def test_author_crash_leaves_card_directory_untouched(tmp_path: Path) -> None:
    card_dir = _card_copy(tmp_path)
    before = {p.name: p.read_bytes() for p in card_dir.rglob("*") if p.is_file()}

    class Boom(ScriptedModel):
        def _generate(self, *args, **kwargs):
            raise RuntimeError("API unavailable")

    with pytest.raises(RuntimeError, match="API unavailable"):
        run_stage_a(card_dir, example_model=_example_author(), detector_model=Boom(replies=[]),
                    work_dir=tmp_path / "work")

    after = {p.name: p.read_bytes() for p in card_dir.rglob("*") if p.is_file()}
    assert after == before


@pytest.mark.parametrize("kwargs", [{"detector_attempts": 0}, {"example_attempts": 0}])
def test_attempts_must_be_positive(tmp_path: Path, kwargs: dict) -> None:
    with pytest.raises(StageAError, match="at least 1"):
        run_stage_a(_card_copy(tmp_path), example_model=ScriptedModel(replies=[]),
                    detector_model=ScriptedModel(replies=[]), **kwargs)


def test_refuses_to_delete_a_foreign_work_dir(tmp_path: Path) -> None:
    foreign = tmp_path / "precious"
    foreign.mkdir()
    (foreign / "notes.txt").write_text("keep me")

    with pytest.raises(StageAError, match="refusing to delete"):
        run_stage_a(_card_copy(tmp_path), example_model=ScriptedModel(replies=[]),
                    detector_model=ScriptedModel(replies=[]), work_dir=foreign)
    assert (foreign / "notes.txt").read_text() == "keep me"
