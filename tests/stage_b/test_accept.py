"""The acceptance checker: the six-part rule, repair once then quarantine, masking.

Every case runs the real approved detectors (``cards/*/detector.sql``) in the sandbox on
a fixture episode with one planted failure.
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date

import pytest

from redflag_sim.cards.schema import Card
from redflag_sim.stage_b import accept
from redflag_sim.stage_b.accept import (
    ApprovedDetector,
    accept_episode,
    cards_needing_review,
)
from redflag_sim.stage_b.episode import run_episode
from redflag_sim.stage_b.spec import Slot, SlotFlag

from .conftest import FIXTURES, REPO

TEMPLATE = (FIXTURES / "structuring_episode.py").read_text()
SETTINGS = {"n_deposits": 4, "window_days": 4, "deposit_amount": 9000, "n_accounts": 2, "n_branches": 2}
SQL_WORDS = re.compile(r"\b(SELECT|FROM|WHERE|JOIN|GROUP BY|HAVING|INTERVAL|LIST)\b")
HASHLIKE = re.compile(r"\b[0-9a-f]{16,}\b")


def _slot(settings=SETTINGS) -> Slot:
    return Slot(
        index=0,
        flags=(SlotFlag("rf_cash_structuring", dict(settings), date(2025, 3, 3), date(2025, 3, 9)),),
        arrangement="single", timing="single", history_start=date(2024, 7, 1),
        seed=3333, branch_seed=2222, period_end=date(2025, 6, 30),
    )


@pytest.fixture(scope="module")
def approved(structuring_card, funnel_card):
    return [
        ApprovedDetector.from_files(card, REPO / "cards" / card.id / "detector.sql")
        for card in (structuring_card, funnel_card)
    ]


def _script(tmp_path, **knobs):
    text = TEMPLATE
    for name, value in knobs.items():
        line = next(line for line in text.splitlines() if line.startswith(f"{name} = "))
        text = text.replace(line, f"{name} = {value}")
    path = tmp_path / f"episode_{len(list(tmp_path.glob('episode_*.py')))}.py"
    path.write_text(text)
    return path


def _check(tmp_path, approved, *, slot=None, attempt=1, prior=None, **knobs):
    cards = {d.flag_id: d.card for d in approved}
    script = _script(tmp_path, **knobs)
    report = run_episode(script, slot or _slot(), cards, tmp_path / f"run_{script.stem}")
    assert report.built, report.error
    result = accept_episode(report, approved, attempt=attempt, max_attempts=3,
                            prior_disagreements=prior or {}, work_dir=tmp_path / f"accept_{script.stem}")
    assert_generator_safe(result, approved)
    return report, result


def assert_generator_safe(result, approved):
    """Feedback: card language only; no detector text, file names or hashes."""
    text = "\n".join(result.feedback)
    assert "detector" not in text.lower()
    assert ".sql" not in text
    assert not SQL_WORDS.search(text), text
    assert not HASHLIKE.search(text), text
    for d in approved:
        assert d.sha256 not in text
        for line in d.detector.read_text().splitlines():
            line = line.strip()
            if len(line) >= 15:
                assert line not in text, line


def test_clean_single_flag_episode_is_accepted_with_jaccard(tmp_path, approved):
    report, result = _check(tmp_path, approved)
    assert result.status == "accepted", result.feedback
    (label,) = result.labels
    assert label.flag_id == "rf_cash_structuring"
    assert label.evidence_jaccard == 1.0
    assert set(label.evidence_txn_ids) == set(report.flag("rf_cash_structuring").tagged_txn_ids)
    assert label.card_version == 1 and len(label.detector_sha256) == 64
    assert label.variation_settings["n_deposits"] == 4
    assert result.feedback == ()
    assert result.record["detectors"]["rf_funnel_account"]["fired"] is False


def test_hits_covering_part_of_the_evidence_fail(tmp_path, approved):
    _, result = _check(tmp_path, approved, PARTIAL_TAG=True)
    assert result.status == "repairable"
    assert any("some of the tagged activity isn't part of the pattern" in f for f in result.feedback)
    assert not result.labels


def test_first_disagreement_is_repairable_then_quarantined(tmp_path, approved, structuring_card):
    # Deposits split across two customers: the card's numbers hold, but "same customer" does not.
    report, first = _check(tmp_path, approved, SPLIT=True)
    assert report.flag("rf_cash_structuring").verdict == "fire"
    assert first.status == "repairable"
    assert first.disagreements == ("rf_cash_structuring",)
    text = "\n".join(first.feedback)
    assert structuring_card.condition("c1").text.strip() in text
    assert "same customer" in text
    _, second = _check(tmp_path, approved, SPLIT=True, prior={"rf_cash_structuring": 1})
    assert second.status == "quarantined"
    assert second.quarantined_flags == ("rf_cash_structuring",)


def test_two_quarantined_slots_flag_the_card_and_one_does_not():
    assert cards_needing_review([(0, "rf_a"), (3, "rf_a"), (1, "rf_b")]) == ["rf_a"]
    assert cards_needing_review([(0, "rf_a"), (0, "rf_a")]) == []
    assert cards_needing_review([]) == []


def test_undefined_oracle_asks_for_an_unambiguous_setting(tmp_path, approved, structuring_card):
    raw = structuring_card.to_dict()
    raw["conditions"][3]["params"]["max_days"].pop("semantics")
    no_semantics = Card.from_dict(raw)
    detectors = [replace(approved[0], card=no_semantics), approved[1]]
    # Monday 17:00 to Saturday 08:00: 6 calendar days, but under 5 x 24 hours.
    report, result = _check(tmp_path, detectors, slot=_slot(settings={}),
                            DEPOSITS='[(0, "17:00"), (2, "12:00"), (5, "08:00")]')
    assert report.flag("rf_cash_structuring").verdict is None
    assert result.status == "repairable"
    assert any("make this setting unambiguous" in f and "c4" in f for f in result.feedback)
    assert result.disagreements == ()


def test_detector_firing_on_history_is_off_target(tmp_path, approved):
    _, result = _check(tmp_path, approved, HISTORY_BURST=True)
    assert result.status == "repairable"
    assert any("outside the tagged red flag" in f for f in result.feedback)


def test_firing_only_on_history_is_off_target_not_a_disagreement(tmp_path, approved):
    _, result = _check(tmp_path, approved, SPLIT=True, HISTORY_BURST=True)
    assert result.status == "repairable"
    assert result.disagreements == ()
    assert any("outside the tagged red flag" in f for f in result.feedback)


def test_unremovable_unintended_hit_is_masked_once_attempts_run_out(tmp_path, approved, funnel_card):
    _, early = _check(tmp_path, approved, FUNNEL_NOISE=True, attempt=1)
    assert early.status == "repairable"
    assert any("rf_funnel_account" in f for f in early.feedback)
    assert funnel_card.condition("c1").text.strip() in "\n".join(early.feedback)
    _, last = _check(tmp_path, approved, FUNNEL_NOISE=True, attempt=3)
    assert last.status == "masked"
    assert [m.flag_id for m in last.masked] == ["rf_funnel_account"]
    assert [label.flag_id for label in last.labels] == ["rf_cash_structuring"]
    assert last.accepted


def test_cited_rows_must_satisfy_the_oracle_too(tmp_path, approved):
    lenient = [replace(approved[0], detector=FIXTURES / "structuring_lenient.sql"), approved[1]]
    _, result = _check(tmp_path, lenient, BIG_AFTER=True)
    assert result.status == "repairable", result.record
    assert any("including untagged transactions near it" in f for f in result.feedback)


def test_mutation_dropping_the_cited_rows_oracle_is_caught(tmp_path, approved, monkeypatch):
    monkeypatch.setattr(accept, "cited_verdict", lambda *args, **kwargs: "fire")
    monkeypatch.setattr(accept, "slot_mismatches", lambda *args, **kwargs: [])  # the drift check also catches it
    lenient = [replace(approved[0], detector=FIXTURES / "structuring_lenient.sql"), approved[1]]
    _, result = _check(tmp_path, lenient, BIG_AFTER=True)
    assert result.status == "accepted"  # what test_cited_rows_must_satisfy_the_oracle_too rejects


def test_mutation_weakening_coverage_to_intersects_is_caught(tmp_path, approved, monkeypatch):
    monkeypatch.setattr(accept, "covers_evidence", lambda tagged, cited: bool(tagged & cited))
    _, result = _check(tmp_path, approved, PARTIAL_TAG=True)
    assert result.status == "accepted"  # what test_hits_covering_part_of_the_evidence_fail rejects


def test_a_failed_build_runs_no_detector(tmp_path, approved, monkeypatch):
    calls = []
    monkeypatch.setattr(accept, "run_detector", lambda *a, **k: calls.append(a))
    script = tmp_path / "broken.py"
    script.write_text("def build():\n    raise ValueError('no world')\n")
    report = run_episode(script, _slot(), {d.flag_id: d.card for d in approved}, tmp_path / "run")
    result = accept_episode(report, approved, attempt=1, max_attempts=3, work_dir=tmp_path / "accept")
    assert calls == []
    assert result.status == "repairable"
    assert result.feedback == (report.error_problem,)
    last = accept_episode(report, approved, attempt=3, max_attempts=3, work_dir=tmp_path / "accept3")
    assert last.status == "failed"


def test_detectors_see_only_an_observable_copy(tmp_path, approved, monkeypatch):
    seen = []
    real = accept.run_detector

    def spy(detector, observable_dir, **kwargs):
        seen.append(observable_dir)
        return real(detector, observable_dir, **kwargs)

    monkeypatch.setattr(accept, "run_detector", spy)
    report, _ = _check(tmp_path, approved)
    assert len(seen) == len(approved)
    for directory in seen:
        assert sorted(p.name for p in directory.iterdir()) == [
            "accounts.csv", "branches.csv", "customers.csv", "transactions.csv"]
        assert not (directory.parent / "answer").exists()
        assert report.world_dir not in directory.parents
