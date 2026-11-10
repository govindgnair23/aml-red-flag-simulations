"""Parameterized examples: build(settings) with the same seed, realized vs requested settings."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from redflag_sim.cards import load_card
from redflag_sim.stage_a.examples import (
    diff_transactions,
    realized_settings,
    run_example,
    settings_mismatches,
)

REPO = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).with_name("fixtures")
POSITIVE = FIXTURES / "structuring_positive.py"


@pytest.fixture(scope="module")
def card():
    return load_card(REPO / "cards" / "rf_cash_structuring")


def _txns(run) -> dict[str, dict[str, str]]:
    with (run.observable_dir / "transactions.csv").open(newline="") as handle:
        return {r["txn_id"]: r for r in csv.DictReader(handle)}


def test_variants_differ_only_inside_the_window(tmp_path: Path) -> None:
    five = run_example(POSITIVE, tmp_path / "five", settings={"n_deposits": 5})
    three = run_example(POSITIVE, tmp_path / "three", settings={"n_deposits": 3})
    assert five.ok and three.ok, (five.error, three.error)

    diff = diff_transactions(five.observable_dir, three.observable_dir)

    assert diff.added + diff.removed + diff.changed > 0
    assert "2025-03-10" <= diff.first_day <= diff.last_day <= "2025-03-13"
    outside = {k: v for k, v in _txns(five).items() if not "2025-03-10" <= v["ts"][:10] <= "2025-03-13"}
    assert outside and all(_txns(three).get(k) == v for k, v in outside.items())


def test_realized_matches_requested_for_a_parameterized_positive(tmp_path: Path, card) -> None:
    requested = {
        "n_deposits": 5, "window_days": 5, "deposit_amount": 9999.99, "n_accounts": 3,
        "n_branches": 4, "window_days_start_time": "17:00", "window_days_end_time": "08:00",
    }
    run = run_example(POSITIVE, tmp_path / "v", settings=requested)
    assert run.ok, run.error

    realized = realized_settings(card, run)

    assert settings_mismatches(card, requested, realized) == []
    assert realized["n_deposits"] == 5
    assert realized["window_days"] == 5
    assert realized["window_days_hours"] == pytest.approx(4 * 24 - 9)
    assert run.declared["n_deposits"] == 5
    assert run.accepts_settings and run.defaults["n_deposits"] == 4


def test_default_run_has_drawn_amounts(tmp_path: Path, card) -> None:
    run = run_example(POSITIVE, tmp_path / "d")

    realized = realized_settings(card, run)

    lo, hi = realized["deposit_amount"]
    assert 8800 <= lo < hi <= 9400
    assert realized["n_deposits"] == 4


def test_script_that_ignores_settings_is_reported(tmp_path: Path, card) -> None:
    ignoring = tmp_path / "ignoring.py"
    ignoring.write_text(
        POSITIVE.read_text().replace("def build(settings=None):", "def build():\n    settings = None")
    )
    requested = {"n_deposits": 2}

    run = run_example(ignoring, tmp_path / "run", settings=requested)
    assert run.ok, run.error
    problems = settings_mismatches(card, requested, realized_settings(card, run))

    assert not run.accepts_settings
    assert problems == ["n_deposits: asked for 2, built 4"]
