"""Background silence on several worlds, and no over-citation (R32)."""

from __future__ import annotations

from pathlib import Path

import pytest

from redflag_sim.cards import load_card
from redflag_sim.detect import run_detector
from redflag_sim.stage_a.checks import background_check, overcitation_check
from redflag_sim.stage_a.examples import run_example
from redflag_sim.stage_a.tools import BACKGROUND_SEEDS, background_worlds

REPO = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).with_name("fixtures")
FUNNEL = REPO / "cards" / "rf_funnel_account"
STRUCTURING = REPO / "cards" / "rf_cash_structuring"

PAYROLL_SQL = """
SELECT [a.customer_id] AS customer_ids, [t.account_id] AS account_ids, [t.txn_id] AS txn_ids,
       t.ts AS window_start, t.ts AS window_end, 'large payroll' AS explanation
FROM transactions AS t JOIN accounts AS a ON a.account_id = t.account_id
WHERE t.code = 'PAYROLL' AND t.amount > 2000
"""


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    return background_worlds(tmp_path_factory.mktemp("background"))


@pytest.fixture(scope="module")
def funnel_positive(tmp_path_factory):
    run = run_example(FUNNEL / "examples" / "positive.py", tmp_path_factory.mktemp("funnel") / "positive")
    assert run.ok, run.error
    return run


def test_background_worlds_mix_segments_and_seeds(worlds) -> None:
    assert len(worlds) == len(BACKGROUND_SEEDS) == 5
    customers = (worlds[0] / "customers.csv").read_text()
    assert "business" in customers and "individual" in customers
    assert (worlds[0] / "transactions.csv").read_text() != (worlds[1] / "transactions.csv").read_text()


def _overcitation(card_dir: Path, detector: Path, run):
    card = load_card(card_dir)
    result = run_detector(detector, run.observable_dir, flag_id=card.id,
                          evidence_txn_ids=list(run.evidence_txn_ids))
    assert result.ok and result.fired, result.error
    return overcitation_check(card, [("positive", run, result)])


def test_funnel_detector_citing_every_debit_fails_over_citation(funnel_positive) -> None:
    check = _overcitation(FUNNEL, FUNNEL / "detector.sql", funnel_positive)

    assert not check.passed
    assert "positive: cited" in check.findings[0]
    assert "do not make the red flag true" in check.feedback[0]


def test_corrected_funnel_detector_passes_over_citation(funnel_positive) -> None:
    check = _overcitation(FUNNEL, FIXTURES / "funnel_outflows.sql", funnel_positive)

    assert check.passed, check.findings


def test_payroll_detector_fails_background_and_names_the_condition(tmp_path: Path, worlds) -> None:
    detector = tmp_path / "detector.sql"
    detector.write_text(PAYROLL_SQL)
    card = load_card(STRUCTURING)

    check = background_check(card, detector, worlds)

    assert not check.passed
    assert "c3.min_count" in check.details["suspects"]
    message = check.feedback[0]
    assert "ordinary bank activity" in message and "c3.min_count" in message
    assert not any(row_id in message for row_id in _ids(worlds[0]))


def _ids(observable: Path) -> list[str]:
    return [line.split(",")[0] for line in (observable / "transactions.csv").read_text().splitlines()[1:]]


@pytest.mark.parametrize(
    ("card_dir", "detector"),
    [(STRUCTURING, FIXTURES / "structuring_calendar.sql"), (FUNNEL, FIXTURES / "funnel_outflows.sql")],
)
def test_correct_detectors_are_silent_on_background(card_dir: Path, detector: Path, worlds) -> None:
    check = background_check(load_card(card_dir), detector, worlds)

    assert check.passed, check.findings


def test_checks_are_deterministic(tmp_path: Path, worlds, funnel_positive) -> None:
    detector = tmp_path / "detector.sql"
    detector.write_text(PAYROLL_SQL)
    card = load_card(STRUCTURING)
    again = background_worlds(tmp_path / "again")

    assert background_check(card, detector, worlds) == background_check(card, detector, again)
    first = _overcitation(FUNNEL, FUNNEL / "detector.sql", funnel_positive)
    assert first == _overcitation(FUNNEL, FUNNEL / "detector.sql", funnel_positive)
