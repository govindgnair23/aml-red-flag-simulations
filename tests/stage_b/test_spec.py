"""Run spec and slot: validation and JSON round-tripping."""

from __future__ import annotations

import json
from datetime import date

import pytest

from redflag_sim.stage_b.allocate import allocate
from redflag_sim.stage_b.spec import Allocation, RunSpec, Slot, SlotFlag, SpecError

from .conftest import make_spec


def test_run_spec_round_trips_through_json():
    spec = make_spec(["rf_cash_structuring", "rf_funnel_account"], n=6, k=2, max_flags=3)
    again = RunSpec.from_dict(json.loads(json.dumps(spec.to_dict())))
    assert again == spec


def test_run_spec_default_k_follows_the_formula():
    # max(1, floor(N * max_flags / targets)), capped at 3
    assert make_spec(["a", "b", "c", "d"], n=10).effective_k == 3
    assert make_spec(["a", "b", "c", "d"], n=2, max_flags=1).effective_k == 1
    assert make_spec(["a", "b", "c", "d"], n=10, k=2).effective_k == 2


@pytest.mark.parametrize("overrides, message", [
    ({"n_episodes": 0}, "n_episodes"),
    ({"flag_ids": ()}, "flag"),
    ({"flag_ids": ("a", "a")}, "duplicate"),
    ({"max_flags": 4}, "max_flags"),
    ({"period_end": date(2023, 1, 1)}, "period"),
    ({"k": 0}, "k"),
])
def test_run_spec_rejects_bad_values(overrides, message):
    with pytest.raises(SpecError, match=message):
        rest = dict(overrides)
        make_spec(rest.pop("flag_ids", ["a", "b"]), **rest)


def test_slot_and_allocation_round_trip(profiles):
    spec = make_spec(list(profiles), n=10, k=2)
    allocation = allocate(spec, profiles)
    again = Allocation.from_dict(json.loads(json.dumps(allocation.to_dict())))
    assert again == allocation
    slot = allocation.slots[0]
    assert Slot.from_dict(json.loads(json.dumps(slot.to_dict()))) == slot


def test_slot_flag_lookup():
    flag = SlotFlag("rf_x", {"n": 3}, date(2025, 1, 1), date(2025, 1, 5))
    slot = Slot(index=0, flags=(flag,), arrangement="single", timing="single",
                history_start=date(2024, 7, 1), seed=1, branch_seed=2)
    assert slot.flag_ids == ("rf_x",)
    assert slot.flag("rf_x") is flag
    assert slot.slot_id == "slot_000"
    assert slot.earliest_window == date(2025, 1, 1)
    with pytest.raises(KeyError):
        slot.flag("rf_y")
