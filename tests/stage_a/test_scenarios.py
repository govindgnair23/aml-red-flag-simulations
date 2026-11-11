"""Scenario selection for the behavior page: few, relevant, highlighted."""

from __future__ import annotations

import json

from redflag_sim.stage_a.scenarios import MAX_SCENARIOS, Scenario, select_scenarios


def test_at_most_eight_and_positive_first(structuring_run) -> None:
    _, result = structuring_run

    scenarios = result.scenarios

    assert 2 <= len(scenarios) <= MAX_SCENARIOS
    assert scenarios[0].id == "positive" and scenarios[0].verdict == "Flagged"
    assert len(select_scenarios(result.card, result, limit=3)) == 3


def test_both_sides_of_a_threshold_are_shown(structuring_run) -> None:
    _, result = structuring_run

    by_param = {}
    for s in result.scenarios[1:]:
        for ref in s.params:
            by_param.setdefault(ref, set()).add(s.verdict)

    assert by_param["c3.min_count"] == {"Flagged", "Not flagged"}
    assert "c2.min_amount" in by_param or "c2.ctr_threshold" in by_param


def test_variant_fixed_during_the_run_is_shown(structuring_run) -> None:
    _, result = structuring_run

    fixed = [s for s in result.scenarios if s.settings == {"deposit_amount": 10000}]

    assert fixed and fixed[0].verdict == "Not flagged" and "corrected" in fixed[0].reason
    assert "$10,000.00" in fixed[0].story


def test_rows_are_relevant_and_deciding_ids_highlighted(structuring_run) -> None:
    _, result = structuring_run

    for s in result.scenarios:
        ids = {r.txn_id for r in s.rows}
        assert s.deciding_ids and set(s.deciding_ids) <= ids
        assert len(s.rows) <= 12  # only the burst, not months of history
        assert all(r.account.startswith("Account ") for r in s.rows)


def test_scenarios_round_trip_and_leak_no_labels(structuring_run) -> None:
    _, result = structuring_run

    data = [s.to_dict() for s in result.scenarios]

    assert [Scenario.from_dict(d) for d in data] == result.scenarios
    text = json.dumps(data)
    assert "rf_cash_structuring" not in text and "evidence" not in text
