"""The run report and the bundle's candidate list, from planted records."""

from __future__ import annotations

from datetime import date

from redflag_sim.stage_b.accept import ApprovedDetector
from redflag_sim.stage_b.bundle import candidate_ids, candidates_md
from redflag_sim.stage_b.combine import CheckResult
from redflag_sim.stage_b.pipeline import SlotRecord
from redflag_sim.stage_b.report import render
from redflag_sim.stage_b.spec import Allocation, Relaxation, RunSpec, Slot, SlotFlag
from redflag_sim.world.institution import Profile

from .conftest import REPO, _simple_card


def _slot(index: int, *flags: str) -> Slot:
    many = len(flags) > 1
    return Slot(index=index, flags=tuple(SlotFlag(f, {}, date(2025, 3, 3), date(2025, 3, 9)) for f in flags),
                arrangement="same_customer" if many else "single", timing="concurrent" if many else "single",
                history_start=date(2024, 7, 1), seed=index, branch_seed=1)


def _label(flag: str) -> dict:
    return {"flag_id": flag, "evidence_txn_ids": ["t1"]}


SPEC = RunSpec("run-x", ("rf_a", "rf_b"), 4, date(2024, 7, 1), date(2025, 6, 30), seed=5)
RECORDS = [
    SlotRecord(_slot(0, "rf_a"), "accepted", 1, labels=(_label("rf_a"),), script="episode.py", world="world"),
    SlotRecord(_slot(1, "rf_a", "rf_b"), "masked", 3, labels=(_label("rf_a"), _label("rf_b")),
               masked=({"flag_id": "rf_c", "reason": "another approved red flag also fired"},),
               script="episode.py", world="world"),
    SlotRecord(_slot(2, "rf_b"), "quarantined", 2, reasons=("Flag rf_b: recheck the conditions.",),
               quarantined_flags=("rf_b",)),
    SlotRecord(_slot(3, "rf_b"), "quarantined", 2, quarantined_flags=("rf_b",)),
]


def _render(**overrides) -> str:
    values = {
        "relaxations": [Relaxation("multi_flag", "only 1 multi-flag slot fits 4 episodes")],
        "checks": [CheckResult("combined data"), CheckResult("investigator cut episode_001", ("a problem",))],
        "problems": [], "status": "short", "review": ["rf_b"], "profile": Profile.default(), "combined": None,
        "background_size": 20,
    }
    values.update(overrides)
    return render(SPEC, Allocation(tuple(r.slot for r in RECORDS)), RECORDS, **values)


def test_the_report_shows_coverage_relaxations_masks_quarantines_and_shortfall():
    text = _render()
    assert "Short:" in text and "2 of 4 planned (short by 2)" in text
    assert "| rf_a | 2 | 1 |" in text and "| rf_b | 1 | 0 |" in text
    assert "Fewer multi-flag episodes than asked: only 1 multi-flag slot fits 4 episodes" in text
    assert "episode_002: rf_c (another approved red flag also fired)" in text
    assert "slot_002 (rf_b): quarantined after 2 attempt(s). Flag rf_b: recheck the conditions." in text
    assert "- rf_b: quarantined or its check failed in two or more episodes" in text
    assert "- investigator cut episode_001: 1 problem(s)" in text
    assert f"Version 0 (sha256 {Profile.default().sha256()[:12]})" in text
    assert "Profile set: not used" in text


def test_a_failed_run_lists_its_problems():
    text = _render(status="failed", problems=["These cards changed during the run: rf_a."])
    assert text.splitlines()[2].startswith("Failed")
    assert "## Problems" in text and "- These cards changed during the run: rf_a." in text


def _approved(*ids: str) -> list[ApprovedDetector]:
    return [ApprovedDetector(_simple_card(i, "P2P_IN"), REPO / "cards" / "x.sql", "0" * 64) for i in ids]


def test_candidate_ids_are_drawn_from_the_seed_and_reveal_no_flag_ids():
    approved = _approved("rf_a", "rf_b", "rf_c")
    ids = candidate_ids(approved, seed=5)
    assert sorted(ids.values()) == ["C01", "C02", "C03"] and set(ids) == {"rf_a", "rf_b", "rf_c"}
    assert ids == candidate_ids(list(reversed(approved)), seed=5)
    assert len({tuple(sorted(candidate_ids(approved, seed=s).items())) for s in range(20)}) > 1
    text = candidates_md(approved, ids)
    assert "rf_" not in text and text.count("## C0") == 3
    assert "Repeated P2P_IN activity." in text
