"""Episode build and measurement per flag (no detectors): the run_episode report."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from redflag_sim.stage_b.episode import run_episode
from redflag_sim.stage_b.spec import Slot, SlotFlag
from redflag_sim.world import World
from redflag_sim.world.export import export

from .conftest import FIXTURES

TEMPLATE = (FIXTURES / "two_flag_episode.py").read_text()
STRUCT = {"n_deposits": 4, "window_days": 4, "deposit_amount": 9000, "n_accounts": 2, "n_branches": 2}
FUNNEL = {"n_deposits": 5, "n_states": 2, "deposit_amount": 4000, "window_days": 10,
          "outflow_channel": "WIRE_OUT", "outflow_ratio": 0.9, "outflow_delay_days": 2}


def _slot(**overrides) -> Slot:
    values = {
        "index": 0,
        "flags": (
            SlotFlag("rf_cash_structuring", STRUCT, date(2025, 1, 6), date(2025, 1, 12)),
            SlotFlag("rf_funnel_account", FUNNEL, date(2025, 2, 24), date(2025, 4, 3)),
        ),
        "arrangement": "same_customer",
        "timing": "sequential",
        "history_start": date(2024, 7, 1),
        "seed": 1111,
        "branch_seed": 2222,
        "min_gap_days": 37,
        "period_end": date(2025, 6, 30),
    }
    values.update(overrides)
    return Slot(**values)


@pytest.fixture
def cards(structuring_card, funnel_card):
    return {"rf_cash_structuring": structuring_card, "rf_funnel_account": funnel_card}


def _script(tmp_path, **knobs):
    text = TEMPLATE
    for name, value in knobs.items():
        lines = [line for line in text.splitlines() if line.startswith(f"{name} = ")]
        assert len(lines) == 1, name
        text = text.replace(lines[0], f"{name} = {value}")
    path = tmp_path / f"episode_{len(list(tmp_path.glob('episode_*.py')))}.py"
    path.write_text(text)
    return path


def _run(tmp_path, cards, slot=None, **knobs):
    script = _script(tmp_path, **knobs)
    return run_episode(script, slot or _slot(), cards, tmp_path / f"run_{script.stem}")


def test_two_flag_episode_measures_each_flag_from_its_own_tags(tmp_path, cards):
    report = _run(tmp_path, cards)
    assert report.built, report.error
    assert report.problems == [], report.problems
    structuring = report.flag("rf_cash_structuring")
    funnel = report.flag("rf_funnel_account")
    assert structuring.realized["n_deposits"] == 4
    assert structuring.realized["deposit_amount"] == 9000
    assert structuring.realized["n_accounts"] == 2
    assert funnel.realized["n_deposits"] == 5
    assert funnel.realized["n_states"] == 2
    assert funnel.realized["deposit_amount"] == 4000
    assert funnel.verdict == "fire" and structuring.verdict == "fire"
    assert set(structuring.tagged_txn_ids).isdisjoint(funnel.tagged_txn_ids)
    assert len(structuring.customer_ids) == 1 and structuring.customer_ids == funnel.customer_ids
    assert report.ok


def test_untagged_cash_inside_the_structuring_window_is_a_clean_window_mismatch(tmp_path, cards):
    report = _run(tmp_path, cards, EXTRA_CASH=True)
    structuring = report.flag("rf_cash_structuring")
    assert structuring.realized["n_deposits"] == 4  # the tag-based measure is unchanged
    assert structuring.window["n_deposits"] == 5
    assert any("n_deposits" in p for p in structuring.clean_mismatches)
    assert any("untagged" in p and "rf_cash_structuring" in p for p in report.problems)
    assert not report.ok


def test_scoped_funnel_ratio_is_measured_on_scoped_debits_and_checked_in_the_window(tmp_path, cards):
    report = _run(tmp_path, cards)
    funnel = report.flag("rf_funnel_account")
    # c4 has a confirmed scope (wires, cash and ATM withdrawals, P2P), so the ratio is no longer exempt.
    assert "outflow_ratio" not in funnel.exempt
    assert funnel.realized["outflow_ratio"] == pytest.approx(0.9, abs=0.01)
    assert "outflow_ratio" in funnel.window
    if funnel.window["outflow_ratio"] != funnel.realized["outflow_ratio"]:
        assert any(p.startswith("outflow_ratio:") for p in funnel.clean_mismatches)


def test_unscoped_ratio_stays_exempt(tmp_path, cards):
    funnel_card = cards["rf_funnel_account"]
    c4 = funnel_card.condition("c4")
    unscoped = replace(funnel_card, conditions=tuple(
        replace(c, scope=None) if c.id == "c4" else c for c in funnel_card.conditions))
    assert c4.scope is not None
    report = _run(tmp_path, {**cards, "rf_funnel_account": unscoped})
    both = report.flag("rf_funnel_account").exempt["outflow_ratio"]
    assert both["window"] is not None and both["window"] != both["tagged"]


def test_missing_and_extra_tags_are_reported(tmp_path, cards):
    report = _run(tmp_path, cards, STRUCT_TAG="True")
    assert any("rf_cash_structuring" in p and "no transactions are tagged" in p for p in report.problems)
    assert any("'evidence'" in p and "not one of this slot's flags" in p for p in report.problems)


def test_same_customer_slot_whose_evidence_spans_two_customers(tmp_path, cards):
    report = _run(tmp_path, cards, SPLIT_CUSTOMER=True)
    assert any("same_customer" in p and "2 customers" in p for p in report.problems)


def test_linked_slot_needs_a_connecting_transfer(tmp_path, cards):
    linked = _slot(arrangement="linked")
    unlinked = _run(tmp_path, cards, slot=linked, SPLIT_CUSTOMER=True)
    assert any("linked" in p and "no transfer" in p for p in unlinked.problems)
    connected = _run(tmp_path, cards, slot=linked, SPLIT_CUSTOMER=True, LINK_TRANSFER=True)
    assert not [p for p in connected.problems if "linked" in p], connected.problems


def test_linked_slot_on_one_customer_is_reported(tmp_path, cards):
    report = _run(tmp_path, cards, slot=_slot(arrangement="linked"))
    assert any("linked" in p and "different customers" in p for p in report.problems)


def test_sequential_windows_that_overlap_are_reported(tmp_path, cards):
    report = _run(tmp_path, cards, FUNNEL_START="date(2025, 1, 7)", FUNNEL_REPLACE="None")
    assert report.built, report.error
    assert any("sequential" in p and "overlap" in p for p in report.problems)


def test_sequential_gap_too_short_is_reported(tmp_path, cards):
    report = _run(tmp_path, cards, slot=_slot(min_gap_days=60))
    assert any("sequential" in p and "60" in p for p in report.problems)


def test_concurrent_slot_needs_overlapping_windows(tmp_path, cards):
    report = _run(tmp_path, cards, slot=_slot(timing="concurrent"))
    assert any("concurrent" in p for p in report.problems)


def test_a_conflict_surfaces_as_a_world_error(tmp_path, cards):
    report = _run(tmp_path, cards, FUNNEL_START="date(2025, 1, 8)")
    assert not report.built
    assert "InterventionConflict" in report.error or "both replace rule" in report.error
    assert report.problems == [report.error_problem]


def test_short_history_is_reported(tmp_path, cards):
    report = _run(tmp_path, cards, HISTORY_START='"2024-11-01"')
    assert any("history" in p for p in report.problems)


def test_tagged_activity_outside_its_window_is_reported(tmp_path, cards):
    slot = _slot()
    shifted = replace(slot.flags[0], window_start=date(2025, 1, 7))
    report = _run(tmp_path, cards, slot=replace(slot, flags=(shifted, slot.flags[1])))
    assert any("rf_cash_structuring" in p and "outside its window" in p for p in report.problems)


def test_activity_after_the_run_period_is_reported(tmp_path, cards):
    report = _run(tmp_path, cards, slot=_slot(period_end=date(2025, 5, 31)))
    assert any("2025-05-31" in p for p in report.problems)


def test_wrong_seeds_are_reported(tmp_path, cards):
    report = _run(tmp_path, cards, slot=_slot(seed=9, branch_seed=8))
    assert any("SEED" in p and "9" in p for p in report.problems)
    assert any("BRANCH_SEED" in p and "8" in p for p in report.problems)


def test_settings_mismatch_and_oracle_failure_are_in_card_language(tmp_path, cards, structuring_card):
    asked = {**STRUCT, "deposit_amount": 10500}
    slot = _slot()
    report = _run(tmp_path, cards, slot=replace(slot, flags=(replace(slot.flags[0], settings=asked), slot.flags[1])))
    assert any("deposit_amount: asked for amounts around 10500" in p and "built 9000" in p for p in report.problems)
    big = _script(tmp_path).read_text().replace('"deposit_amount": 9000', '"deposit_amount": 10000')
    script = tmp_path / "big.py"
    script.write_text(big)
    report = run_episode(script, _slot(), cards, tmp_path / "big_run")
    c2 = structuring_card.condition("c2").text.strip()
    assert any(c2 in p for p in report.problems), report.problems


def test_same_script_and_seed_give_byte_identical_exports(tmp_path, cards):
    script = _script(tmp_path)
    a = run_episode(script, _slot(), cards, tmp_path / "a")
    b = run_episode(script, _slot(), cards, tmp_path / "b")
    for name in ("customers", "accounts", "transactions", "branches"):
        assert (a.world_dir / "observable" / f"{name}.csv").read_bytes() == \
            (b.world_dir / "observable" / f"{name}.csv").read_bytes()
    assert (a.world_dir / "answer" / "evidence.csv").read_bytes() == (b.world_dir / "answer" / "evidence.csv").read_bytes()


def test_same_branch_seed_gives_identical_branch_tables(tmp_path):
    exports = []
    for seed in (1, 2):
        world = World(seed=seed, branch_seed=77)
        customer = world.add_customer(occupation="nurse", onboarded="2025-01-01")
        world.open_account(customer, opened="2025-01-02", opening_balance=100)
        exports.append(export(world, tmp_path / f"w{seed}").observable_dir)
    assert (exports[0] / "branches.csv").read_bytes() == (exports[1] / "branches.csv").read_bytes()
    assert (exports[0] / "customers.csv").read_bytes() != (exports[1] / "customers.csv").read_bytes()
    assert World(seed=1).branches != World(seed=1, branch_seed=77).branches
    assert World(seed=5).branches == World(seed=5).branches


def test_report_text_is_generator_facing(tmp_path, cards):
    report = _run(tmp_path, cards, EXTRA_CASH=True)
    text = report.format()
    assert "rf_cash_structuring" in text and "n_deposits" in text
    assert "detector" not in text.lower()


def test_mechanical_times_are_reported_in_generator_language(tmp_path, cards):
    report = _run(tmp_path, cards, FIXED_CLOCK="True")
    assert report.built, report.error
    problems = [p for p in report.problems if "times look computed" in p]
    assert len(problems) == 1
    assert problems[0].startswith("Flag rf_cash_structuring: CASH_DEPOSIT")
    assert "same time of day (11:00)" in problems[0]
    assert "detector" not in problems[0].lower()
    assert not report.ok
