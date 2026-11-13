"""The coverage allocator: placement, pairing, arrangement and timing, strata and dates."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from datetime import timedelta

import pytest

from redflag_sim.stage_b.allocate import (
    AllocationError,
    allocate,
    allowed_configs,
    card_window_days,
    measured_codes,
    months_before,
    simulate_conflicts,
)

from .conftest import make_spec

CASH = ("rf_cash_structuring", "rf_funnel_account")
DISJOINT = ("rf_rapid_wires", "rf_p2p_inflows")


def _counts(allocation):
    return Counter(f for s in allocation.slots for f in s.flag_ids)


def test_ten_episodes_four_flags_k2(profiles):
    allocation = allocate(make_spec(list(profiles), n=10, k=2), profiles)
    assert len(allocation.slots) == 10
    counts = _counts(allocation)
    assert all(counts[f] >= 2 for f in profiles), counts
    multi = [s for s in allocation.slots if len(s.flags) > 1]
    assert len(multi) >= 2
    assert not [r for r in allocation.relaxations if r.kind in ("left_out", "under_placed")]


def test_every_slot_has_one_to_max_flags_and_no_duplicates(profiles):
    allocation = allocate(make_spec(list(profiles), n=7, max_flags=3), profiles)
    for slot in allocation.slots:
        assert 1 <= len(slot.flags) <= 3
        assert len(set(slot.flag_ids)) == len(slot.flag_ids)


def test_fewer_slots_than_targets_names_the_flags_left_out(profiles):
    flags = list(profiles)[:3]
    allocation = allocate(make_spec(flags, n=2, max_flags=1), profiles)
    left_out = [r for r in allocation.relaxations if r.kind == "left_out"]
    assert [r.flag_id for r in left_out] == [flags[2]]
    assert flags[2] in left_out[0].detail
    assert flags[2] not in _counts(allocation)


def test_too_few_multi_flag_slots_is_a_relaxation(profiles):
    allocation = allocate(make_spec(["rf_cash_structuring"], n=4), profiles)
    assert all(len(s.flags) == 1 for s in allocation.slots)
    assert any(r.kind == "multi_flag" for r in allocation.relaxations)


def test_same_spec_and_seed_give_identical_slots(profiles):
    spec = make_spec(list(profiles), n=10)
    assert allocate(spec, profiles) == allocate(spec, profiles)
    other = allocate(replace(spec, seed=spec.seed + 1), profiles)
    assert other.slots != allocate(spec, profiles).slots


def test_strata_cover_each_dimension_range(profiles):
    allocation = allocate(make_spec(["rf_rapid_wires"], n=4, k=3), profiles)
    card = profiles["rf_rapid_wires"].card
    placed = [s.flag("rf_rapid_wires") for s in allocation.slots]
    assert len(placed) >= 3
    for dim in card.variation_dimensions:
        lo, hi = dim.range
        values = sorted(f.settings[dim.name] for f in placed)
        third = (hi - lo) / 3
        assert lo <= values[0] < lo + third + 1, (dim.name, values)
        assert hi - third - 1 < values[-1] <= hi, (dim.name, values)
        for value in values:
            assert lo <= value <= hi


def test_settings_have_dimension_types(profiles):
    allocation = allocate(make_spec(list(profiles), n=10), profiles)
    for slot in allocation.slots:
        for flag in slot.flags:
            card = profiles[flag.flag_id].card
            assert set(flag.settings) == {d.name for d in card.variation_dimensions}
            for dim in card.variation_dimensions:
                value = flag.settings[dim.name]
                stat = (dim.measure or {}).get("stat")
                if dim.values is not None:
                    assert value in dim.values
                elif stat in ("count", "span_days", "distinct_accounts", "distinct_branches",
                              "distinct_branch_states", "outflow_delay_days"):
                    assert isinstance(value, int)
                else:
                    assert round(value, 2) == value


def test_conflicting_interventions_are_never_paired_in_a_conflicting_way(profiles):
    # Structuring and funnel both replace cash_deposits: never in overlapping windows on one customer.
    configs = allowed_configs([profiles[f] for f in CASH])
    assert ("same_customer", "concurrent") not in configs
    assert ("same_customer", "sequential") in configs
    spec = make_spec(list(profiles), n=12, k=3, min_multi=4)
    allocation = allocate(spec, profiles)
    multi = [s for s in allocation.slots if len(s.flags) > 1]
    assert multi
    for slot in multi:
        simulate_conflicts(slot, [profiles[f] for f in slot.flag_ids])  # raises on a conflict


def test_same_named_interventions_are_never_on_one_customer(profiles):
    a = profiles["rf_rapid_wires"]
    b = replace(profiles["rf_p2p_inflows"], interventions=a.interventions)
    configs = allowed_configs([a, b])
    assert all(arrangement == "linked" for arrangement, _ in configs)


def test_structuring_and_funnel_are_sequential_with_the_longer_gap(profiles):
    spec = make_spec(list(CASH), n=6, k=3, min_multi=3)
    allocation = allocate(spec, profiles)
    pairs = [s for s in allocation.slots if set(s.flag_ids) == set(CASH)]
    assert pairs
    gap = max(card_window_days(profiles[f].card) for f in CASH)
    assert gap == 37  # funnel: 30-day burst plus 7 days of outflow
    for slot in pairs:
        assert slot.timing == "sequential"
        first, second = sorted(slot.flags, key=lambda f: f.window_start)
        assert first.window_end < second.window_start
        assert (second.window_start - first.window_end).days - 1 >= gap
        assert slot.min_gap_days == gap


def test_shared_cash_code_blocks_concurrency_even_when_linked(profiles):
    # The funnel card measures all codes (its outflow ratio has no code filter).
    assert measured_codes(profiles["rf_cash_structuring"].card) == {"CASH_DEPOSIT"}
    assert "CASH_DEPOSIT" in measured_codes(profiles["rf_funnel_account"].card)
    assert all(timing == "sequential" for _, timing in allowed_configs([profiles[f] for f in CASH]))


def test_disjoint_cards_can_be_concurrent(profiles):
    configs = allowed_configs([profiles[f] for f in DISJOINT])
    assert ("same_customer", "concurrent") in configs
    allocation = allocate(make_spec(list(DISJOINT), n=4, k=2, min_multi=2), profiles)
    concurrent = [s for s in allocation.slots if s.timing == "concurrent"]
    assert concurrent
    for slot in concurrent:
        a, b = slot.flags
        assert a.window_start <= b.window_end and b.window_start <= a.window_end


def test_mixed_run_has_both_arrangements_and_timings(profiles):
    allocation = allocate(make_spec(list(profiles), n=8, k=2, min_multi=3), profiles)
    multi = [s for s in allocation.slots if len(s.flags) > 1]
    assert len(multi) >= 3
    assert {s.arrangement for s in multi} == {"same_customer", "linked"}
    assert {s.timing for s in multi} == {"sequential", "concurrent"}
    singles = [s for s in allocation.slots if len(s.flags) == 1]
    assert all(s.arrangement == "single" and s.timing == "single" for s in singles)


def test_no_multi_flag_slot_is_unrelated_customers(profiles):
    allocation = allocate(make_spec(list(profiles), n=10, min_multi=4), profiles)
    for slot in allocation.slots:
        if len(slot.flags) > 1:
            assert slot.arrangement in ("same_customer", "linked")
        else:
            assert slot.arrangement == "single"


def test_windows_inside_the_period_with_six_months_of_history(profiles):
    spec = make_spec(list(profiles), n=10)
    allocation = allocate(spec, profiles)
    for slot in allocation.slots:
        assert spec.period_start <= slot.history_start
        assert slot.history_start <= months_before(slot.earliest_window, 6)
        for flag in slot.flags:
            assert months_before(flag.window_start, 6) >= spec.period_start
            assert flag.window_start <= flag.window_end <= spec.period_end


def test_windows_are_spread_across_the_period(profiles):
    spec = make_spec(list(profiles), n=10)
    starts = sorted(s.earliest_window for s in allocate(spec, profiles).slots)
    usable = (spec.period_end - months_before_inverse(spec)).days
    assert (starts[-1] - starts[0]).days > usable / 2


def months_before_inverse(spec):
    # The first day a window may start: six months after the period starts.
    day = spec.period_start
    while months_before(day, 6) < spec.period_start:
        day += timedelta(days=1)
    return day


def test_period_too_short_is_an_error(profiles):
    spec = make_spec(list(CASH), n=2, k=1, min_multi=1)
    short = replace(spec, period_end=spec.period_start + timedelta(days=200))
    with pytest.raises(AllocationError, match="run period"):
        allocate(short, profiles)


def test_slot_seeds_are_distinct_and_branch_seed_shared(profiles):
    allocation = allocate(make_spec(list(profiles), n=10), profiles)
    assert len({s.seed for s in allocation.slots}) == 10
    assert len({s.branch_seed for s in allocation.slots}) == 1


def test_unknown_flag_is_an_error(profiles):
    with pytest.raises(AllocationError, match="rf_unknown"):
        allocate(make_spec(["rf_unknown"], n=2), profiles)
