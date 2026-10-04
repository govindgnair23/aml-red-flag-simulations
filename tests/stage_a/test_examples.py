from __future__ import annotations

from pathlib import Path

import pytest

from redflag_sim.cards import load_card
from redflag_sim.stage_a.examples import ExampleRun, check_example_set, run_example

REPO = Path(__file__).resolve().parents[2]
CARD = load_card(REPO / "cards" / "rf_cash_structuring")


def _run(name: str, expected: str | None, breaks: str | None, evidence: tuple[str, ...] = ("t1",)) -> ExampleRun:
    return ExampleRun(name=name, script=Path(f"{name}.py"), ok=True, expected=expected, breaks=breaks,
                      evidence_txn_ids=evidence)


def _valid_runs() -> dict[str, ExampleRun]:
    runs = {"positive": _run("positive", "fire", None)}
    for c in CARD.conditions:
        runs[f"near_miss_{c.id}"] = _run(f"near_miss_{c.id}", "silent", c.id)
    return runs


def test_valid_set_has_no_problems() -> None:
    assert check_example_set(CARD, _valid_runs()) == []


@pytest.mark.parametrize(
    ("name", "run", "problem"),
    [
        ("positive", _run("positive", "silent", None), "positive.py must declare EXPECTED = 'fire'"),
        ("positive", _run("positive", "fire", None, evidence=()), "positive.py tags no transactions"),
        ("near_miss_c2", _run("near_miss_c2", "silent", "c3"), "near_miss_c2.py must declare EXPECTED = 'silent' and BREAKS = 'c2'"),
        ("extra", _run("extra", "fire", None), "extra.py is not an expected example name"),
    ],
)
def test_declaration_problems_are_reported(name: str, run: ExampleRun, problem: str) -> None:
    runs = _valid_runs()
    runs[name] = run

    assert any(problem in p for p in check_example_set(CARD, runs))


def test_script_that_exits_early_is_a_failed_run(tmp_path: Path) -> None:
    script = tmp_path / "positive.py"
    script.write_text("raise SystemExit(0)\n")

    run = run_example(script, tmp_path / "out")

    assert not run.ok
    assert "no world was exported" in run.error
